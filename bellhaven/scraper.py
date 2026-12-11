"""Crawl the Bellhaven website and return every community.

It follows every internal link from the home page instead of only paging through
/communities. At least one community (Findlay) is linked from the home page and
is missing from the directory, so a directory-only scraper would lose it.
"""
import re
import urllib.request
from html.parser import HTMLParser
from urllib.parse import urljoin, urlsplit

MAX_PAGES = 500


class ScrapeError(RuntimeError):
    """The site could not be read completely, so nothing should be proposed from it."""


class _Page(HTMLParser):
    """Collects links, the h1, visible text, and each <dt> label with its <dd> lines."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.links, self.h1, self.text, self.details = [], "", [], {}
        self._in, self._label = None, None

    def handle_starttag(self, tag, attrs):
        if tag == "a":
            self.links.append(dict(attrs).get("href") or "")
        if tag in ("h1", "dt", "dd"):
            self._in = tag

    def handle_endtag(self, tag):
        if tag in ("h1", "dt", "dd"):
            self._in = None

    def handle_data(self, data):
        data = " ".join(data.split())
        if not data:
            return
        self.text.append(data)
        if self._in == "h1":
            self.h1 = (self.h1 + " " + data).strip()
        elif self._in == "dt":
            self._label = data
            self.details[data] = []
        elif self._in == "dd" and self._label:
            self.details[self._label].append(data)


def parse(html):
    page = _Page()
    page.feed(html)
    return page


def parse_community(url, html):
    page = parse(html)
    address = page.details.get("Address", [])
    match = re.match(r"(.+),\s*([A-Z]{2})\s+(\d{5})", address[-1]) if len(address) >= 2 else None
    if not page.h1 or not match:
        raise ScrapeError(f"Could not read name and address from {url}. Did the page layout change?")
    first = lambda label: (page.details.get(label) or [""])[0]
    return {
        "url": url,
        "name": page.h1,
        "street": " ".join(address[:-1]),
        "city": match.group(1),
        "state": match.group(2),
        "zip": match.group(3),
        "care": page.details.get("Care Offerings", []),
        "administrator": first("Administrator"),
        "phone": first("Phone"),
    }


def _fetch(url):
    with urllib.request.urlopen(url, timeout=30) as response:
        return response.read().decode("utf-8")


def scrape(base_url, fetch=_fetch):
    """Return (locations, warnings). Raises ScrapeError if the crawl looks incomplete."""
    host = urlsplit(base_url).netloc
    queue, seen, locations = [base_url + "/"], set(), []
    in_directory, listed, claimed = set(), None, None

    while queue:
        url = queue.pop(0)
        if url in seen:
            continue
        seen.add(url)
        if len(seen) > MAX_PAGES:
            raise ScrapeError(f"Stopped after {MAX_PAGES} pages. The site may have a link loop.")
        try:
            html = fetch(url)
        except OSError as error:
            raise ScrapeError(f"Could not load {url}: {error}") from error

        page, path = parse(html), urlsplit(url).path
        links = []
        for href in page.links:
            parts = urlsplit(urljoin(url, href))
            if parts.netloc == host and not parts.path.startswith(("/api", "/crm")):
                links.append(parts._replace(fragment="").geturl())
        queue.extend(links)

        text = " ".join(page.text)
        if re.fullmatch(r"/communities/[\w-]+", path):
            locations.append(parse_community(url, html))
        elif path == "/communities":
            in_directory.update(l for l in links if re.search(r"/communities/[\w-]+$", l))
            found = re.search(r"(\d+) communities listed", text)
            listed = int(found.group(1)) if found else listed
        elif path == "/":
            found = re.search(r"serve (\d+) communities", text)
            claimed = int(found.group(1)) if found else None

    if not locations:
        raise ScrapeError("No communities found on the website.")
    if listed is not None and len(in_directory) != listed:
        raise ScrapeError(f"Directory says {listed} communities but {len(in_directory)} were linked.")

    warnings = []
    for location in locations:
        location["in_directory"] = location["url"] in in_directory
        if not location["in_directory"]:
            warnings.append(f"{location['name']} is on the website but missing from its directory.")
    if claimed is not None and claimed != len(locations):
        warnings.append(f"Home page claims {claimed} communities but {len(locations)} were found.")
    return locations, warnings
