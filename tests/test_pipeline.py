"""Full runs against an in-memory copy of the CRM sandbox. No network, no real writes."""
import copy
import json
from pathlib import Path

import pytest

from bellhaven import app, config, executor, matcher, normalize, run, scraper
from bellhaven.store import Store

DATA = Path(__file__).parent / "fixtures"
load = lambda name: json.loads((DATA / f"{name}.json").read_text())
BELLHAVEN = "0015QAPLGS3FVYEEEM"
TIFFIN, SANDUSKY, MILLSTONE = "001U6RW32TY0WSXZZB", "001SXSF4ELF0Z2LGDM", "0017JP8Z1UQ763BVK3"


class FakeCrm:
    def __init__(self):
        self.rows = {a["account_id"]: a for a in load("accounts")}
        self.writes, self.fail_updates = 0, False

    def accounts(self):
        return copy.deepcopy(list(self.rows.values()))

    def contacts(self):
        return load("contacts")

    def get(self, account_id):
        return copy.deepcopy(self.rows[account_id])

    def create(self, fields):
        self.writes += 1
        blank = {k: "" for k in next(iter(self.rows.values()))}
        new = {**blank, "lifetime_revenue": 0, "outstanding_ar": 0, **fields, "account_id": f"NEW{self.writes}"}
        self.rows[new["account_id"]] = new
        return self._named(new)

    def update(self, account_id, fields):
        if self.fail_updates:
            raise app.CrmError("offline")
        self.writes += 1
        self.rows[account_id].update(fields)
        return self._named(self.rows[account_id])

    def _named(self, row):
        row["parent_name"] = self.rows[row["parent_id"]]["name"] if row["parent_id"] else ""
        return copy.deepcopy(row)


@pytest.fixture
def crm():
    return FakeCrm()


@pytest.fixture
def store():
    return Store(":memory:")


def go(store, crm, locations=None):
    return run.run(store, crm, "x", scrape=lambda _: (locations or load("locations"), []))


def pending(store, kind=None):
    return [r for r in store.all() if r["status"] == "pending" and kind in (None, r["body"]["kind"])]


def about(store, text):
    return next(r for r in store.all() if text in r["body"]["title"])


def approve_all(store, crm):
    for _ in range(2):  # second pass picks up items that had to wait for another one
        for row in pending(store):
            app.decide(store, crm, row["id"], "approve", "")


def test_every_location_is_accounted_for(store, crm):
    summary = go(store, crm)
    kinds = {}
    for row in pending(store):
        kinds[row["body"]["kind"]] = kinds.get(row["body"]["kind"], 0) + 1
    assert len(summary["matches"]) == 35
    assert kinds == {"reparent": 4, "duplicate": 7, "chow": 2, "chow_link": 1, "rename": 3,
                     "fix_zip": 1, "address": 1, "create": 4, "review": 2}
    assert crm.writes == 0  # a run only queues


def test_sop_keeps_old_account_untouched(store, crm):
    go(store, crm)
    before = crm.get(TIFFIN)
    app.decide(store, crm, about(store, "Bellhaven of Tiffin")["id"], "approve", "")
    old = crm.get(TIFFIN)
    new = crm.get(old["chow_current_account"])
    assert {**old, "chow_current_account": ""} == before
    assert new["parent_id"] == BELLHAVEN and new["name"] == "Bellhaven of Tiffin"


def test_sold_facility_links_to_existing_account(store, crm):
    go(store, crm)
    app.decide(store, crm, about(store, "Sold: Bellhaven of Sandusky")["id"], "approve", "")
    old = crm.get(SANDUSKY)
    assert old["chow_current_account"] == MILLSTONE
    assert old["parent_id"] == BELLHAVEN and old["status"] == "Active"


def test_lookalikes_are_not_matched(store, crm):
    go(store, crm)
    assert about(store, "Create Amberly Manor")
    assert about(store, "Create Bellhaven at Union Square")


def test_rerun_after_decisions_proposes_nothing(store, crm):
    go(store, crm)
    app.decide(store, crm, about(store, "PO box")["id"], "reject", "Mailing address")
    approve_all(store, crm)
    assert {r["status"] for r in store.all()} == {"applied", "rejected"}
    writes, rows = crm.writes, len(store.all())
    counts = go(store, crm)["counts"]
    assert counts["new"] == 0 and counts["still_open"] == 0
    assert (crm.writes, len(store.all())) == (writes, rows)


def test_rejections_survive_reruns(store, crm):
    go(store, crm)
    for row in pending(store):
        app.decide(store, crm, row["id"], "reject", "")
    assert go(store, crm)["counts"]["already_decided"] == 25
    assert not pending(store) and crm.writes == 0


def test_end_state(store, crm):
    go(store, crm)
    approve_all(store, crm)
    live = [a for a in crm.accounts() if a["parent_id"] == BELLHAVEN and a["status"] == "Active"
            and not matcher.settled(a)]
    want = {(normalize.name(l["name"]), l["city"]) for l in load("locations")}
    assert sorted(want) == sorted((normalize.name(a["name"]), a["billing_city"]) for a in live)


def test_changed_account_is_refused(store, crm):
    go(store, crm)
    row = about(store, "Lima")
    crm.rows["001LGFPBJY4N9MB6KL"]["outstanding_ar"] = 900  # AR appears after the proposal
    app.decide(store, crm, row["id"], "approve", "")
    assert store.get(row["id"])["status"] == "failed" and crm.writes == 0
    go(store, crm)  # the next run switches to the SOP path
    assert store.get(row["id"])["status"] == "withdrawn"
    assert about(store, "Change of ownership: Bellhaven Crossings of Lima")["status"] == "pending"


def test_sop_guard_blocks_a_bad_proposal(store, crm):
    account = crm.get(TIFFIN)
    op = matcher._patch(account, {"parent_id": BELLHAVEN})
    with pytest.raises(executor.Refused, match="Billing SOP"):
        executor.apply(crm, store, {"id": "x", "ops": [op]})


def test_retry_does_not_create_twice(store, crm):
    go(store, crm)
    row = about(store, "Bellhaven of Tiffin")
    crm.fail_updates = True
    app.decide(store, crm, row["id"], "approve", "")
    assert store.get(row["id"])["status"] == "failed"
    crm.fail_updates = False
    app.decide(store, crm, row["id"], "approve", "")
    assert store.get(row["id"])["status"] == "applied"
    assert sum(a["account_id"].startswith("NEW") for a in crm.accounts()) == 1


def test_dependent_duplicate_waits(store, crm):
    go(store, crm)
    row = about(store, "Duplicate: Kettering Care Centre")
    app.decide(store, crm, row["id"], "approve", "")
    assert store.get(row["id"])["status"] == "pending" and crm.writes == 0


def test_half_empty_site_stops_the_run(store, crm):
    go(store, crm)
    with pytest.raises(scraper.ScrapeError):
        go(store, crm, load("locations")[:10])


def test_scraper_finds_home_page_only_community():
    card = lambda name: f"<h1>{name}</h1><dl><dt>Address</dt><dd>1 Main St<br>Lima, OH 45801</dd></dl>"
    site = {"http://s/": 'We serve 2 communities <a href="/communities">x</a><a href="/communities/hidden">y</a>',
            "http://s/communities": '1 communities listed <a href="/communities/a">A</a>',
            "http://s/communities/a": card("A"), "http://s/communities/hidden": card("Hidden")}
    found, warnings = scraper.scrape("http://s", fetch=site.__getitem__)
    assert {l["name"] for l in found} == {"A", "Hidden"}
    assert warnings == ["Hidden is on the website but missing from its directory."]


@pytest.mark.parametrize("a,b", [("750 Stewart Road", "750 Stewart Rd"), ("3313 Wilmington Pk", "3313 Wilmington Pike"),
                                 ("4850 NW Sylvania Ave", "4850 Northwest Sylvania Avenue")])
def test_streets(a, b):
    assert normalize.street(a) == normalize.street(b)
