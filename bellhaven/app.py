"""Local app: see how certain each change is, fix values by hand, then sync.

    python -m bellhaven.app      then open http://127.0.0.1:8765

The daily job only fills the list. Nothing reaches the CRM until someone clicks Sync to CRM.
"""
import hmac
import json
import time
from urllib.request import Request, urlopen
from pathlib import Path
import secrets
import threading
from html import escape
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, quote, urlsplit

from . import config, notes, ownership, run, sync, veracity
from .crm import Crm, CrmError
from .scraper import ScrapeError
from .store import Store

PORT = 8765
STATIC = Path(__file__).parent / "static"
PICTURES = {f"/img/{name}": name for name in ("customer-journey.png", "gtm-gap-map.png")}  # nothing else is served
FORM_KEY = secrets.token_hex(16)   # stops other websites from posting to this app
WRITE_LOCK = threading.Lock()      # one sync at a time, so a double click cannot write twice
KEY = f'<input type="hidden" name="key" value="{FORM_KEY}">'

VIEWS = {"all": "All", "Active": "Active", "review": "Needs Review", "duplicate": "Duplicate"}
ORDER = [veracity.ACTIVE, veracity.REVIEW, veracity.DUPLICATE]

TABS = {"pending": "To sync", "applied": "Synced", "rejected": "Left out",
        "why": "Why it matters", "notes": "How it works"}

CSS = """
:root { --ink:#1d2730; --mute:#5d6b77; --line:#dce2e7; --bg:#f4f6f8; --go:#17694a; --no:#a33a2c; --blue:#20598c; }
* { box-sizing:border-box } body { margin:0; background:var(--bg); color:var(--ink); font:15px/1.5 "Segoe UI",system-ui,sans-serif }
header { background:#fff; border-bottom:1px solid var(--line); position:sticky; top:0; z-index:2 }
.in { max-width:1000px; margin:0 auto; padding:14px 20px } header .in { display:flex; gap:18px; align-items:center; flex-wrap:wrap }
h1 { font-size:18px; margin:0 } h2 { font-size:18px; margin:34px 0 2px } h3 { font-size:16px; margin:0 }
a { color:var(--blue) } .mute { color:var(--mute); font-size:13px } nav { display:flex; gap:4px; flex:1; flex-wrap:wrap }
nav a { padding:6px 12px; border-radius:6px; text-decoration:none; color:var(--ink) } nav a.on { background:#e3ebf2; font-weight:600 }
.card { background:#fff; border:1px solid var(--line); border-radius:8px; padding:18px; margin:12px 0; scroll-margin-top:80px }
.top { display:flex; justify-content:space-between; gap:12px; align-items:start }
.tag { font-size:12px; border-radius:4px; padding:2px 8px; background:#e8edf1; white-space:nowrap }
.High { background:#dcefe6; color:var(--go) } .Low { background:#f8e7d2; color:#80490a }
ul { margin:8px 0; padding-left:20px } table { border-collapse:collapse; width:100%; margin:8px 0; font-size:14px }
th,td { text-align:left; padding:5px 10px 5px 0; border-bottom:1px solid var(--line); vertical-align:top; overflow-wrap:anywhere }
th { color:var(--mute); font-weight:500; font-size:13px } .scroll { overflow-x:auto }
.change { background:#f2f7fb; border-left:3px solid var(--blue); padding:8px 14px; margin:12px 0 } .old { color:var(--mute); text-decoration:line-through }
.yes { color:var(--go) } .diff { color:var(--no); font-weight:600 } summary { cursor:pointer; margin-top:8px }
form { margin:0 } .act { display:flex; gap:8px; margin-top:12px; flex-wrap:wrap }
button { font:inherit; border:1px solid var(--line); background:#fff; border-radius:6px; padding:7px 16px; cursor:pointer }
button.go { background:var(--go); border-color:var(--go); color:#fff } button.no { color:var(--no); border-color:var(--no) }
body { padding-bottom:120px }
.jobbar { display:flex; gap:10px; align-items:center; margin-left:auto; font-size:13px } .job { text-decoration:none; white-space:nowrap }
.bar { position:fixed; left:0; right:0; bottom:0; background:#fff; border-top:1px solid var(--line); z-index:3 }
.bar button { width:100%; font-size:24px; font-weight:700; padding:18px; border-radius:10px; background:var(--go); border-color:var(--go); color:#fff }
.label { font-weight:700; white-space:nowrap; text-align:right } .label small { display:block; font-weight:400; font-size:12px; color:var(--mute) } .low { color:var(--no) } .mid { color:#8a5200 } .good { color:var(--go) }
.vals th, .vals td:first-child { white-space:nowrap; overflow-wrap:normal }
[inert] input, [inert] select { border-color:transparent; background:none; padding-left:0; appearance:none; color:inherit; opacity:1 }
td input { width:100%; min-width:120px; margin:1px 0; padding:4px 8px } tr.will td:first-child { border-left:3px solid var(--blue); padding-left:8px }
button:disabled { opacity:.45; cursor:not-allowed } input { font:inherit; padding:7px 10px; border:1px solid var(--line); border-radius:6px; flex:1; min-width:180px }
.field { display:block; margin:10px 0; max-width:440px } .field input,.field select { display:block; width:100%; margin-top:3px }
select { font:inherit; padding:7px 10px; border:1px solid var(--line); border-radius:6px; background:#fff }
.wide { flex-basis:100%; font-size:14px } .wide input { min-width:0; flex:none }
details.owner { margin:10px 0; padding:8px 14px; border-left:3px solid var(--blue); background:#f3f8fc } .why img { width:100%; border-radius:8px; display:block } .msg { padding:10px 14px; border-radius:6px; margin:14px 0; background:#dcefe6 } .err { background:#f9e1dd } .note { background:#fbf3dc }
@media (max-width:640px) {
  header { position:static } nav { flex-wrap:nowrap; overflow-x:auto; flex-basis:100% } nav a { white-space:nowrap }
  .bar button { font-size:19px; padding:12px } .bar .in { padding:10px 20px } body { padding-bottom:90px }
}
"""


def crm_link(account_id, text=None):
    url = f"{config.BASE_URL}/crm/{config.TOKEN}/accounts/{quote(account_id)}"
    return f'<a href="{escape(url)}" target="_blank" rel="noreferrer">{escape(text or account_id)}</a>'


def label(proposal):
    color = {veracity.ACTIVE: "good", veracity.DUPLICATE: "mute", veracity.REVIEW: "low"}[proposal["label"]]
    why = f'<small>{escape(proposal["label_why"])}</small>' if proposal["label_why"] else ""
    return f'<span class="label {color}">{escape(proposal["label"])}{why}</span>'


# ---------- one item on the list ----------

def render_values(row, proposal, typed, open_item):
    """Each value on the website, in the CRM, and after the sync."""
    editable = open_item and proposal["kind"] in sync.EDITABLE
    old = next((op["expect"] for op in proposal["ops"] if op["action"] == "update"), None)
    after = {**sync.planned(proposal), **typed}
    lines = []
    for v, label in veracity.LABELS.items():
        fields = veracity.FIELDS[v]
        if old is None:
            now = "not in the CRM"
        elif v == "parent":
            now = proposal["accounts"][0]["parent"]
        else:
            now = " ".join(str(old.get(f) or "") for f in fields)
        if v == "parent":
            moves = any("parent_id" in op["fields"] for op in proposal["ops"])
            value = escape(config.PARENT_NAME if moves else now)
        elif editable:
            value = "".join(f'<input name="{row["id"]}:{f}" aria-label="{label} ({f})" value="{escape(after[f])}">' for f in fields)
        else:
            value = escape(" ".join(after[f] for f in fields))
        # Every field is shown. The ones that change are marked with a blue bar.
        lines.append(f'<tr class="{"will" if v in proposal["at_stake"] else "same"}"><td>{label}</td>'
                     f'<td>{escape(proposal["website"].get(v, "not listed"))}</td><td>{escape(now)}</td><td inert>{value}</td></tr>')
    if editable and "status" in after:
        options = "".join(f'<option value="{k}"{" selected" if k == after["status"] else ""}>{label}</option>'
                          for k, label in sync.ARCHIVE.items())
        lines.append(f'<tr class="will"><td>Status</td><td></td><td>{escape(old["status"])}</td><td inert>'
                     f'<select name="{row["id"]}:status" aria-label="Status">{options}</select></td></tr>')
    elif old is not None:
        status = next((op["fields"]["status"] for op in proposal["ops"] if "status" in op["fields"]), old["status"])
        lines.append(f'<tr class="{"will" if status != old["status"] else "same"}"><td>Status</td><td></td>'
                     f'<td>{escape(old["status"] or "")}</td><td>{escape(status or "")}</td></tr>')
    # A change of ownership keeps the old account as it is, so this column is the new account.
    after_label = "New account after sync" if old is not None and any(op["action"] == "create" for op in proposal["ops"]) \
        else "After sync"
    return ('<div class="scroll"><table class="vals"><tr><th></th><th>Website</th><th>CRM now</th>'
            f'<th>{after_label}</th></tr>' + "".join(lines) + "</table></div>")


def render_change(op, names):
    """Exactly what will be written, field by field."""
    rows = []
    for field, value in op["fields"].items():
        shown = {"$NEW_ID": "the new account's id"}.get(value, value)
        if value in names:
            shown = f"{names[value]} ({value})"
        rows.append(f"<tr><th>{escape(field)}</th><td>{escape(str(shown))}</td></tr>")
    title = "Create a new account" if op["action"] == "create" else f"Update {escape(names.get(op['account_id'], op['account_id']))}"
    return f'<div class="change"><b>{title}</b><div class="scroll"><table>{"".join(rows)}</table></div></div>'


def render_account(account):
    facts = (f"{escape(account['name'])} · {escape(account['parent'])} · {escape(account['status'])} · "
             f"revenue ${account['revenue']:,.0f} · open AR ${account['ar']:,.0f}")
    lines = "".join(
        f"<tr><th>{escape(e['label'])}</th><td>{escape(e['site'])}</td><td>{escape(e['crm'])}</td>"
        f"<td class=\"{'yes' if e['ok'] else 'diff'}\">{'agrees' if e['ok'] else 'differs'}</td></tr>"
        for e in account["evidence"])
    return f'<p>{facts}</p><div class="scroll"><table>{lines}</table></div>'


def render_owner(owner, look):
    """Who the account belonged to, who it belongs to now, and how to find out if that is unclear."""
    rows = "".join(f"<tr><th>{escape(label)}</th><td>{escape(value)}</td></tr>" for label, value in owner["rows"])
    title, steps = {"gone": ("Not a current client", ownership.GONE_STEPS),
                    "archive": ("Steps to find the owner or archive", ownership.ARCHIVE_STEPS),
                    "owner": ("Steps to verify the owner", ownership.OWNER_STEPS)}[owner["steps"]]
    # One line on items that are likely right. Open on the ones that need a person.
    return (f'<details class="owner"{" open" if look else ""}>'
            f'<summary><b class="{"good" if owner["verified"] else "low"}">{escape(owner["verdict"])}</b></summary>'
            f'<div class="scroll"><table>{rows}</table></div><b>{title}</b><ol>'
            + "".join(f"<li>{escape(s)}</li>" for s in steps) + "</ol></details>")


def render_card(row, names, typed=None):
    p = sync.with_edits(row)
    open_item = row["status"] in ("pending", "failed")
    out = [f'<div class="card" id="{p["id"]}"><div class="top"><h3>{escape(p["title"])}</h3>'
           f'{label(p)}</div>',
           "<ul>" + "".join(f"<li>{escape(w)}</li>" for w in p["why"]) + "</ul>" if p["why"] else ""]
    if row["message"]:
        out.append(f'<div class="msg {"err" if row["status"] == "failed" else ""}">{escape(row["message"])}</div>')
    if p["advice"] and open_item:
        out.append(f'<div class="msg note">{escape(p["advice"])}</div>')
    if p.get("owner"):
        out.append(render_owner(p["owner"], p["label"] == veracity.REVIEW or not p["owner"]["verified"]))
    out.append(render_values(row, p, typed or {}, open_item))
    links = f' · <a href="{escape(p["source_url"])}" target="_blank" rel="noreferrer">Website page</a>' if p["source_url"] else ""
    out.append("<details><summary>Evidence and exact changes</summary>" + "".join(render_change(op, names) for op in p["ops"])
               + "".join(map(render_account, p["accounts"])) + "</details>")
    out.append('<p class="mute">' + " · ".join(crm_link(a["id"], f"{a['name']} in the CRM") for a in p["accounts"]) + links + "</p>")
    if row["created_account"]:
        out.append(f'<p>{crm_link(row["created_account"], "Open the new account in the CRM")}</p>')
    if open_item:
        out.append(f'<button class="go" name="only" value="{p["id"]}">Sync this one</button> ')
        out.append(f'<button class="no" formaction="/leave-out" name="one" value="{p["id"]}">Leave out</button> ')
        if p["kind"] in sync.EDITABLE:
            out.append('<button type="button" class="edit">Edit</button>')
        else:
            out.append('<button type="button" disabled title="This only links or closes an account">Edit</button>')
    elif row["status"] == "rejected":
        out.append(f'<button formaction="/put-back" name="one" value="{p["id"]}">Put back</button>')
    return "".join(out) + "</div>"


# ---------- pages ----------

WORKFLOW_RUNS = ("https://api.github.com/repos/jonathanchristophergriffiths-hue/bellhaven-crm-sync"
                 "/actions/workflows/daily.yml/runs?per_page=1")
_github = {"at": 0.0, "text": ""}


def job_status():
    """Proof the daily job runs: GitHub's last run of it, from GitHub's public API.
    Kept for five minutes so the page stays fast."""
    if time.time() - _github["at"] > 300:
        try:
            with urlopen(Request(WORKFLOW_RUNS, headers={"User-Agent": "bellhaven-crm-sync"}), timeout=4) as answer:
                last = json.load(answer)["workflow_runs"][0]
            ok = last["conclusion"] == "success"
            when = last["created_at"][5:16].replace("T", " ")
            how = "scheduled" if last["event"] == "schedule" else "by hand"
            _github["text"] = (f'<a class="job {"good" if ok else "low"}" href="{escape(last["html_url"])}" target="_blank" '
                               f'rel="noreferrer" title="Runs daily at 14:07 UTC on GitHub Actions. Click for the log.">'
                               f'Daily job {"passed" if ok else escape(last["conclusion"] or last["status"])} '
                               f'{escape(when)} UTC, {how}</a>')
        except (OSError, ValueError, KeyError, IndexError):
            _github["text"] = '<span class="job mute">Daily job status not available</span>'
        _github["at"] = time.time()
    return _github["text"]


def waiting(rows, view="all"):
    """Items still to write: Active first, then Needs Review, then duplicates."""
    rows = [(sync.with_edits(r)["label"], r) for r in rows if r["status"] in ("pending", "failed")]
    want = {"all": None, "review": veracity.REVIEW, "duplicate": veracity.DUPLICATE}.get(view, view)
    return [r for lab, r in sorted(rows, key=lambda x: ORDER.index(x[0])) if want in (None, lab)]


def render_list(rows, names, typed):
    """All items sit in one form, so typed values are saved whichever button is clicked."""
    cards = "".join(render_card(r, names, typed.get(r["id"])) for r in rows) or '<div class="card">Nothing here.</div>'
    # The first button is what the Enter key presses, so a disabled one keeps Enter from starting a sync.
    return f'<form method="post" action="/sync">{KEY}<button disabled hidden></button>{cards}'


def render_page(store, tab="pending", extra="", message="", error="", typed=None, view="all"):
    rows, last = store.all(), store.last_run()
    groups = {"pending": waiting(rows), "applied": [r for r in rows if r["status"] == "applied"],
              "rejected": [r for r in rows if r["status"] == "rejected"]}
    names = {a["id"]: a["name"] for r in rows for a in r["body"]["accounts"]}
    for r in rows:
        for op in r["body"]["ops"]:
            if "parent_id" in op["fields"]:  # show the parent's name instead of a bare id
                names.setdefault(op["fields"]["parent_id"], config.PARENT_NAME)
    tabs = "".join(f'<a href="/?tab={t}" class="{"on" if t == tab else ""}">{label}'
                   f'{f" ({len(groups[t])})" if t in groups else ""}</a>' for t, label in TABS.items())
    body = []
    if message:
        body.append(f'<div class="msg">{escape(message)}</div>')
    if error:
        body.append(f'<div class="msg err" role="alert">{escape(error)}</div>')
    if tab in groups:
        if tab == "pending" and last:
            body += [f'<div class="msg note">{escape(w)}</div>' for w in last["warnings"]]
        shown = groups[tab]
        if tab == "pending":
            shown = waiting(rows, view)
            body.append("<nav>" + "".join(f'<a href="/?view={v}" class="{"on" if v == view else ""}">{name} '
                                          f'({len(waiting(rows, v))})</a>' for v, name in VIEWS.items()) + "</nav>")
        body.append(render_list(shown, names, typed or {}))
        if tab == "pending":
            # Only the items on screen are sent, so a view can be synced by itself.
            ids = "".join(f'<input type="hidden" name="id" value="{r["id"]}">' for r in shown)
            count = f" ({len(shown)})" if shown else ""
            label = "Sync to CRM"
            body.append(f'<div class="bar"><div class="in"><input type="hidden" name="view" value="{view}">{ids}'
                        f'<button>{label}{count}</button></div></div>')
        body.append("</form>")
    else:
        body.append(extra)
    return (f'<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width">'
            f"<title>Bellhaven CRM sync</title><style>{CSS}</style><header><div class=\"in\"><h1>Bellhaven CRM sync</h1>"
            f'<nav>{tabs}</nav><form class="jobbar" method="post" action="/check">{KEY}{job_status()}'
            f'<button title="Run the daily check now. It only reads.">Check now</button></form></div></header><main class="in">{"".join(body)}</main>'
            "<script>document.addEventListener('click', e => { if (!e.target.matches('.edit')) return;"
            "e.target.closest('.card').classList.add('editing'); const cells = e.target.closest('.card').querySelectorAll('td[inert]');"
            "cells.forEach(c => c.removeAttribute('inert')); e.target.disabled = true; e.target.textContent = 'Editing';"
            "e.target.closest('.card').querySelector('td input').focus(); });"
            "document.addEventListener('submit', e => setTimeout(() => {"
            "document.querySelectorAll('button').forEach(b => b.disabled = true);"
            "if (e.submitter && e.submitter.closest('.bar')) e.submitter.textContent = 'Syncing...'; }));</script></html>")


# ---------- actions ----------

def typed_values(form):
    """{item id: {field: value}} from inputs named "id:field"."""
    out = {}
    for key, value in form.items():
        item, colon, field = key.partition(":")
        if colon:
            out.setdefault(item, {})[field] = value
    return out


def save_typed(store, typed):
    """Save what was typed. Returns a message for each item that needs fixing."""
    problems = []
    for item, values in typed.items():
        row = store.get(item)
        if row and row["status"] in ("pending", "failed"):
            try:
                store.save_edits(item, sync.check_edits(row["body"], values))
            except ValueError as error:
                problems.append(f"{row['body']['title']}: {error}")
    return problems


def sync_now(store, crm, ids):
    """Write the items, then check the website again so the list is current. Returns (message, error)."""
    sync.sync(store, crm, ids)
    rows = [store.get(i) for i in dict.fromkeys(ids)]
    written = sum(bool(r) and r["status"] == "applied" for r in rows)
    failed = sum(bool(r) and r["status"] == "failed" for r in rows)
    error = f"{failed} could not be written. The reason is on each one." if failed else ""
    try:
        run.run(store, crm, config.BASE_URL)
    except (ScrapeError, CrmError, ValueError) as problem:
        error = f"{error} The list could not be refreshed: {problem}".strip()
    return f"{written} written to the CRM and checked. The website was checked again." if written else "" if error else "List is up to date.", error


class Handler(BaseHTTPRequestHandler):
    def _send(self, status, body="", location=None):
        data = body.encode()
        self.send_response(status)
        if location:
            self.send_header("Location", location)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        url = urlsplit(self.path)
        if url.path in PICTURES:
            data = (STATIC / PICTURES[url.path]).read_bytes()
            self.send_response(200)
            self.send_header("Content-Type", "image/png")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            return self.wfile.write(data)
        if url.path != "/":
            return self._send(404, "Not found")
        query = parse_qs(url.query)
        tab, view = query.get("tab", ["pending"])[0], query.get("view", ["all"])[0]
        view = view if view in VIEWS else "all"
        tab = tab if tab in TABS else "pending"
        store = Store(config.DB_PATH)
        try:
            extra = notes.page() if tab == "notes" else ""
            if tab == "why":
                extra = notes.why_page()
            self._send(200, render_page(store, tab, extra, view=view))
        except CrmError as error:
            self._send(502, f"Could not read the CRM: {escape(str(error))}")
        finally:
            store.close()

    def do_POST(self):
        size = int(self.headers.get("Content-Length") or 0)
        fields = parse_qs(self.rfile.read(size).decode(), keep_blank_values=True)
        form = {k: v[0] for k, v in fields.items()}
        if not hmac.compare_digest(form.get("key", "").encode(), FORM_KEY.encode()):
            return self._send(403, "This page is out of date. Go back and reload it.")
        with WRITE_LOCK:
            store, crm = Store(config.DB_PATH), Crm(config.BASE_URL, config.TOKEN)
            try:
                self._act(store, crm, form, fields)
            except CrmError as error:
                self._send(502, f"The CRM did not answer: {escape(str(error))}")
            finally:
                store.close()

    def _act(self, store, crm, form, fields):
        item = store.get(form.get("one", ""))
        if self.path == "/sync":
            typed, view = typed_values(form), form.get("view") if form.get("view") in VIEWS else "all"
            ids = [form["only"]] if "only" in form else fields.get("id", [])
            problems = save_typed(store, {i: v for i, v in typed.items() if i in ids})
            save_typed(store, {i: v for i, v in typed.items() if i not in ids})  # kept, but they cannot block this sync
            if problems:  # nothing is written until every typed value is usable
                return self._send(400, render_page(store, error="Nothing was written. " + " ".join(problems), typed=typed, view=view))
            message, error = sync_now(store, crm, ids)
            return self._send(200, render_page(store, message=message, error=error, view=view))
        if self.path == "/leave-out":
            save_typed(store, typed_values(form))
            if item and item["status"] in ("pending", "failed"):
                store.decide(item["id"], "rejected")
            return self._send(303, location="/")
        if self.path == "/put-back":
            if item and item["status"] == "rejected":
                store.decide(item["id"], "pending")
            return self._send(303, location="/?tab=rejected")
        if self.path == "/check":  # the same job cron and GitHub run every day. It only reads.
            try:
                summary = run.run(store, crm, config.BASE_URL)
            except (ScrapeError, ValueError) as problem:
                return self._send(200, render_page(store, error=f"Check stopped, nothing changed: {problem}"))
            counts = summary["counts"]
            return self._send(200, render_page(store, message=f"Checked {summary['locations']} communities. "
                                                              f"{counts['new']} new, {counts['still_open']} still waiting."))
        return self._send(404, "Not found")

    def log_message(self, *args):
        pass


def main():
    config.require()
    print(f"Bellhaven CRM sync: http://127.0.0.1:{PORT}  (Ctrl+C to stop)")
    ThreadingHTTPServer(("127.0.0.1", PORT), Handler).serve_forever()


if __name__ == "__main__":
    main()
