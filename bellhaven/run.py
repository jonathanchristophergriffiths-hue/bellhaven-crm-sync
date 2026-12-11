"""Daily job: scrape, match, queue proposals. It never writes to the CRM.

    python -m bellhaven.run
"""
import sys

from . import config, matcher, scraper
from . import normalize as norm
from .crm import Crm, CrmError
from .store import Store


def run(store, crm, base_url, scrape=scraper.scrape):
    locations, warnings = scrape(base_url)
    previous = store.last_run()
    if previous and len(locations) < 0.8 * previous["locations"]:
        raise scraper.ScrapeError(f"Found {len(locations)} communities, down from {previous['locations']}. "
                                  "Stopping so a broken page does not flag good accounts as gone.")
    # Remember when each website phone was first seen, so the newest record can win.
    seen = store.first_seen({l["url"]: norm.phone(l["phone"]) for l in locations if l["phone"]})
    result = matcher.build(locations, crm.accounts(), crm.contacts(), config.PARENT_NAME, seen)
    summary = {"locations": len(locations), "counts": store.sync(result["proposals"]),
               "warnings": warnings + result["warnings"], "matches": result["matches"],
               "unlisted": result["unlisted"]}
    store.log_run(summary)
    return summary


def main():
    config.require()
    store = Store(config.DB_PATH)
    try:
        summary = run(store, Crm(config.BASE_URL, config.TOKEN), config.BASE_URL)
    except (scraper.ScrapeError, CrmError, ValueError) as error:
        sys.exit(f"Run stopped, nothing queued: {error}")
    finally:
        store.close()
    print(f"{summary['locations']} communities on the website")
    print(", ".join(f"{k.replace('_', ' ')}: {v}" for k, v in summary["counts"].items()))
    for warning in summary["warnings"]:
        print("Note:", warning)


if __name__ == "__main__":
    main()
