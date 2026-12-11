"""Full runs against an in-memory copy of the CRM sandbox. No network, no real writes."""
import copy
import json
from pathlib import Path

import pytest

from bellhaven import app, config, contacts, executor, matcher, normalize, ownership, rules, run, scraper, sync, systems, veracity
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


def push(store, crm, *ids):
    sync.sync(store, crm, ids)


def push_all(store, crm):
    push(store, crm, *[r["id"] for r in app.waiting(store.all())])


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
    push(store, crm, about(store, "Bellhaven of Tiffin")["id"])
    old = crm.get(TIFFIN)
    new = crm.get(old["chow_current_account"])
    assert {**old, "chow_current_account": ""} == before
    assert new["parent_id"] == BELLHAVEN and new["name"] == "Bellhaven of Tiffin"


def test_sold_facility_links_to_existing_account(store, crm):
    go(store, crm)
    push(store, crm, about(store, "Sold: Bellhaven of Sandusky")["id"])
    old = crm.get(SANDUSKY)
    assert old["chow_current_account"] == MILLSTONE
    assert old["parent_id"] == BELLHAVEN and old["status"] == "Active"


def test_lookalikes_are_not_matched(store, crm):
    go(store, crm)
    assert about(store, "Create Amberly Manor")
    assert about(store, "Create Bellhaven at Union Square")


def test_rerun_after_decisions_proposes_nothing(store, crm):
    go(store, crm)
    store.decide(about(store, "PO box")["id"], "rejected")
    push_all(store, crm)
    assert {r["status"] for r in store.all()} == {"applied", "rejected"}
    writes, rows = crm.writes, len(store.all())
    counts = go(store, crm)["counts"]
    assert counts["new"] == 0 and counts["still_open"] == 0
    assert (crm.writes, len(store.all())) == (writes, rows)


def test_rejections_survive_reruns(store, crm):
    go(store, crm)
    for row in pending(store):
        store.decide(row["id"], "rejected")
    assert go(store, crm)["counts"]["already_decided"] == 25
    assert not pending(store) and crm.writes == 0


def test_end_state(store, crm):
    go(store, crm)
    push_all(store, crm)
    live = [a for a in crm.accounts() if a["parent_id"] == BELLHAVEN and a["status"] == "Active"
            and not matcher.settled(a)]
    want = {(normalize.name(l["name"]), l["city"]) for l in load("locations")}
    assert sorted(want) == sorted((normalize.name(a["name"]), a["billing_city"]) for a in live)


def test_changed_account_is_refused(store, crm):
    go(store, crm)
    row = about(store, "Lima")
    crm.rows["001LGFPBJY4N9MB6KL"]["outstanding_ar"] = 900  # AR appears after the proposal
    push(store, crm, row["id"])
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
    push(store, crm, row["id"])
    assert store.get(row["id"])["status"] == "failed"
    crm.fail_updates = False
    push(store, crm, row["id"])
    assert store.get(row["id"])["status"] == "applied"
    assert sum(a["account_id"].startswith("NEW") for a in crm.accounts()) == 1


def test_item_is_not_written_without_the_one_it_points_to(store, crm):
    go(store, crm)
    row = about(store, "Duplicate: Kettering Care Centre")
    push(store, crm, row["id"])
    assert store.get(row["id"])["status"] == "failed" and crm.writes == 0


def test_half_empty_site_stops_the_run(store, crm):
    go(store, crm)
    with pytest.raises(scraper.ScrapeError):
        go(store, crm, load("locations")[:10])


def test_scraper_finds_home_page_only_community():
    card = lambda name, number=1: (
        f"<title>{name} — Parent Co</title><h1>{name}</h1><dl><dt>Address</dt><dd>{number} Main St<br>Lima, OH 45801"
        "</dd><dt>Care Offerings</dt><dd><span>Assisted Living</span></dd></dl>")
    site = {"http://s/": 'We serve 2 communities <a href="/communities">x</a><a href="/communities/hidden">y</a>',
            "http://s/communities": '1 communities listed <a href="/communities/a">A</a>',
            "http://s/communities/a": card("A"), "http://s/communities/hidden": card("Hidden", 2)}
    found, warnings = scraper.scrape("http://s", fetch=site.__getitem__)
    assert {l["name"] for l in found} == {"A", "Hidden"}
    assert warnings == ["Hidden is on the website but missing from its directory."]
    site["http://s/communities/hidden"] = card("Hidden", 1)
    with pytest.raises(scraper.ScrapeError, match="same address"):
        scraper.scrape("http://s", fetch=site.__getitem__)


@pytest.mark.parametrize("revenue,ar,locked", [(100, 50, True), (100, 0, False), (0, 50, False), (0, 0, False),
                                               (None, None, False)])
def test_billing_sop_both_halves(store, crm, revenue, ar, locked):
    crm.rows[TIFFIN].update(lifetime_revenue=revenue, outstanding_ar=ar)
    before = crm.get(TIFFIN)
    go(store, crm)
    push_all(store, crm)
    after = crm.get(TIFFIN)
    if locked:
        new = crm.get(after["chow_current_account"])
        assert new["parent_id"] == BELLHAVEN
        assert {**after, "chow_current_account": ""} == before
    else:
        assert after["parent_id"] == BELLHAVEN and not after["chow_current_account"]
        assert sum(a["billing_street"] == before["billing_street"] for a in crm.accounts()) == 1


def test_formatting_is_not_a_difference_but_real_ones_are(store, crm):
    results = {m["location"]: m for m in go(store, crm)["matches"]}
    for name in ("Bellhaven Healthcare Centre of Ashland", "Bellhaven of Marion", "Bellhaven Woods of Toledo"):
        assert results[name]["differences"] == [] and results[name]["result"] == "Confident match"
    assert results["Bellhaven of Zanesville"]["differences"] == ["parent", "name"]
    assert results["Bellhaven of Portsmouth"]["differences"] == ["address"]


def test_wrong_care_type_is_proposed(store, crm):
    crm.rows["001W5G121A7SMRP58M"]["care_type"] = "Memory Care"
    go(store, crm)
    op = about(store, "Fix details: Bellhaven of Wooster")["body"]["ops"][0]
    assert op["fields"]["care_type"] == "Skilled Nursing"


def test_one_account_cannot_match_two_locations(store, crm):
    locations = load("locations")
    locations.append({**locations[0], "name": "Copy"})
    with pytest.raises(ValueError, match="matches both"):
        go(store, crm, locations)
    assert not store.all()


def test_locked_account_beside_a_movable_one_only_gets_the_link(store, crm):
    crm.rows["001B7XZAA3AFALS9GP"].update(parent_id="001FJZYHR7MLFMNPLL")
    crm.rows["001WR41PYNWXCAE2X4"].update(lifetime_revenue=10, outstanding_ar=10)
    go(store, crm)
    op = about(store, "Link old account to current one: Kettering Care Centre")["body"]["ops"][0]
    assert list(op["fields"]) == ["chow_current_account"]


@pytest.mark.parametrize("a,b", [("750 Stewart Road", "750 Stewart Rd"), ("3313 Wilmington Pk", "3313 Wilmington Pike"),
                                 ("4850 NW Sylvania Ave", "4850 Northwest Sylvania Avenue")])
def test_streets(a, b):
    assert normalize.street(a) == normalize.street(b)


# ---------- field rules and customer updates ----------

WOOSTER = "001W5G121A7SMRP58M"
MOVE = {"account_id": WOOSTER, "told_by": "Ray Amato", "billing_street": "9 New Rd", "billing_city": "Wooster",
        "billing_state": "oh", "billing_zip": "44691"}


def test_address_cannot_change_without_its_zip(store, crm):
    for missing in ("billing_zip", "billing_city", "billing_state"):
        with pytest.raises(contacts.Invalid, match="needs its own"):
            contacts.submit(store, crm, {**MOVE, missing: ""})
    with pytest.raises(contacts.Invalid, match="follow the street"):
        contacts.submit(store, crm, {"account_id": WOOSTER, "told_by": "Ray", "billing_zip": "44691"})
    op = matcher._patch(crm.get(WOOSTER), {"billing_street": "9 New Rd"})
    with pytest.raises(executor.Refused, match="needs its own"):
        executor.apply(crm, store, {"id": "x", "ops": [op]})
    assert crm.writes == 0


@pytest.mark.parametrize("bad", [{"billing_zip": "446"}, {"billing_state": "Ohio"}, {"phone": "555"}, {"told_by": " "},
                                 {"account_id": TIFFIN}, {"name": "New name"}])
def test_bad_customer_updates_are_not_queued(store, crm, bad):
    with pytest.raises(contacts.Invalid):
        contacts.submit(store, crm, {**MOVE, **bad})
    assert not store.all()


def test_customer_update_waits_for_review_then_stays_on_the_account(store, crm):
    go(store, crm)
    update = contacts.submit(store, crm, {**MOVE, "phone": "330 555 0101"})
    assert crm.writes == 0
    go(store, crm)  # the daily run must not drop it
    assert store.get(update)["status"] == "pending"
    push(store, crm, update)
    saved = crm.get(WOOSTER)
    assert (saved["billing_street"], saved["billing_zip"], saved["phone"]) == ("9 New Rd", "44691", "(330) 555-0101")
    assert WOOSTER in store.confirmed()
    # The website still has the old address. That is a question for the reviewer, not a second account.
    go(store, crm)
    assert not any("Create Bellhaven of Wooster" in r["body"]["title"] for r in store.all())
    op = about(store, "Fix details: Bellhaven of Wooster")["body"]["ops"][0]
    assert {"billing_street", "billing_city", "billing_state", "billing_zip"} <= set(op["fields"])


def test_check_in_is_due_after_six_months():
    account = {"updated_at": "2026-12-11 17:02:19Z"}
    assert str(rules.check_in_due(account, None)) == "2027-06-11"
    assert str(rules.check_in_due(account, "2027-01-01")) == "2027-07-02"


def test_contact_page_escapes_input(store, crm):
    html = contacts.page(store, crm, "k", {"told_by": '"><script>x'}, "<b>bad</b>")
    assert "<script>" not in html and "<b>bad</b>" not in html


def test_the_daily_run_never_writes(store, crm):
    go(store, crm)
    go(store, crm)
    assert crm.writes == 0


# ---------- veracity, manual entry and sync ----------

def shown(store, text):
    return sync.with_edits(about(store, text))


def test_parent_counts_most_and_more_matches_mean_higher_scores():
    same = dict.fromkeys(veracity.WEIGHTS, True)
    drop = {v: veracity.percent({**same, v: 0}) for v in same}
    assert min(drop, key=drop.get) == "parent"
    assert veracity.percent({**same, "name": 0}) > veracity.percent({**same, "name": 0, "address": 0})


def test_least_certain_is_first(store, crm):
    go(store, crm)
    scores = [sync.with_edits(r)["score"] for r in app.waiting(store.all())]
    assert scores == sorted(scores) and len(scores) == 25
    assert all(s % 10 == 0 for s in scores)
    assert shown(store, "Bellhaven of Coldwater")["score"] == 30  # owner not found
    assert shown(store, "PO box")["score"] == 50
    assert shown(store, "Move to Bellhaven: Kettering")["score"] == 60  # only the address agrees
    assert shown(store, "Create Bellhaven of Batavia")["score"] == 90  # good data the CRM does not have yet


def test_typed_value_is_written_and_survives_a_daily_run(store, crm):
    go(store, crm)
    row = about(store, "Create Bellhaven of Batavia")
    values = {**sync.planned(row["body"]), "phone": "513-555-0102"}
    assert app.save_typed(store, {row["id"]: values}) == []
    go(store, crm)
    assert shown(store, "Create Bellhaven of Batavia")["ops"][0]["fields"]["phone"] == "(513) 555-0102"
    push(store, crm, row["id"])
    assert crm.get(store.get(row["id"])["created_account"])["phone"] == "(513) 555-0102"


def test_typed_street_takes_its_zip_along(store, crm):
    go(store, crm)
    row = about(store, "Chesterton")
    app.save_typed(store, {row["id"]: {**sync.planned(row["body"]), "billing_street": "5 Oak St"}})
    push(store, crm, row["id"])
    saved = crm.get("0013NUZQHQUEZ8DXEG")
    assert store.get(row["id"])["status"] == "applied"
    assert (saved["billing_street"], saved["billing_zip"], saved["name"]) == ("5 Oak St", "46304", "Bellhaven of Chesterton")


def test_typed_values_never_touch_a_preserved_account(store, crm):
    go(store, crm)
    before = crm.get(TIFFIN)
    row = about(store, "Bellhaven of Tiffin")
    app.save_typed(store, {row["id"]: {**sync.planned(row["body"]), "name": "Typed name"}})
    push(store, crm, row["id"])
    old = crm.get(TIFFIN)
    assert {**old, "chow_current_account": ""} == before
    assert crm.get(old["chow_current_account"])["name"] == "Typed name"
    sold = about(store, "Sold: Bellhaven of Sandusky")
    assert app.save_typed(store, {sold["id"]: {"name": "x"}})  # refused: nothing to edit there


def test_bad_typed_value_is_reported(store, crm):
    go(store, crm)
    row = about(store, "Create Bellhaven of Batavia")
    problems = app.save_typed(store, {row["id"]: {**sync.planned(row["body"]), "billing_zip": "12"}})
    assert "five digits" in problems[0] and store.get(row["id"])["edits"] == {}


def test_page_escapes_typed_values(store, crm):
    go(store, crm)
    row = about(store, "Create Bellhaven of Batavia")
    assert "<script>x" not in app.render_page(store, typed={row["id"]: {"name": '"><script>x'}})


# ---------- connected systems ----------

def test_each_log_names_the_account_and_field(store, crm):
    systems.copy_to_all(store, crm.accounts())
    crm.rows[WOOSTER]["phone"] = "(555) 000-0000"
    for system in systems.DOWNSTREAM:
        systems.run_log(store, crm, "x", system)
    logs = store.load_logs()
    assert len(logs["support"]["problems"]) == 1 and "phone" in logs["support"]["problems"][0]
    assert logs["billing"]["problems"] == [] == logs["marketing"]["problems"]  # they do not hold the phone
    systems.copy_to(store, "support", crm.accounts())
    systems.run_log(store, crm, "x", "support")
    assert store.load_logs()["support"]["problems"] == []


def test_crm_log_finds_a_value_that_changed_back(store, crm):
    go(store, crm)
    push_all(store, crm)
    systems.run_log(store, crm, "x", "crm")
    assert store.load_logs()["crm"]["problems"] == []
    crm.rows["0013NUZQHQUEZ8DXEG"]["name"] = "Chesterton Senior Commons"
    systems.run_log(store, crm, "x", "crm")
    assert "name was written as" in store.load_logs()["crm"]["problems"][0]


def test_new_account_missing_downstream_is_reported(store, crm):
    go(store, crm)
    systems.copy_to_all(store, crm.accounts())
    push(store, crm, about(store, "Create Bellhaven of Batavia")["id"])
    assert any("has not arrived here" in p for p in systems.compare_copy(store, "billing", crm.accounts()))


def test_stage_logs_find_their_own_errors(store, crm):
    go(store, crm)
    site = lambda _: (load("locations")[:30], [])
    systems.run_log(store, crm, "x", "scraper", scrape=site)
    crm.rows[WOOSTER]["outstanding_ar"] = "unknown"
    systems.run_log(store, crm, "x", "engine")
    crm.rows[WOOSTER]["outstanding_ar"] = 0
    crm.rows[TIFFIN]["parent_id"] = "gone"
    systems.run_log(store, crm, "x", "billing")
    logs = store.load_logs()
    assert "30 communities" in logs["scraper"]["problems"][0]
    assert "cannot be read" in logs["engine"]["problems"][0] and "Kettering" in logs["engine"]["notes"][0]
    assert "no parent account" in logs["billing"]["problems"][0]


def test_refused_write_shows_in_the_crm_log(store, crm):
    go(store, crm)
    crm.fail_updates = True
    push(store, crm, about(store, "Lima")["id"])
    systems.run_log(store, crm, "x", "crm")
    assert "offline" in store.load_logs()["crm"]["problems"][0]


COLDWATER = "0016PVXH4B25HWR7QE"


def test_unlisted_account_needs_review_and_a_current_client_is_called(store, crm):
    go(store, crm)
    body = about(store, "website: Bellhaven of Coldwater")["body"]
    assert body["ops"][0]["fields"]["status"] == "Needs Review" and "archive" in body["advice"]
    crm.rows[COLDWATER]["lifetime_revenue"] = 500
    go(store, crm)
    body = about(store, "website: Bellhaven of Coldwater")["body"]
    assert body["ops"][0]["fields"]["status"] == "Needs Review" and "Call" in body["advice"]
    crm.rows[COLDWATER]["outstanding_ar"] = 50
    go(store, crm)
    row = about(store, "website: Bellhaven of Coldwater")
    assert "open AR" in app.save_typed(store, {row["id"]: {**sync.planned(row["body"]), "status": "Inactive"}})[0]


@pytest.mark.parametrize("revenue,call", [(500, True), (0, False)])
def test_a_customer_who_moved_keeps_their_account(store, crm, revenue, call):
    """New street, city and phone. The name, care and administrator did not change."""
    crm.rows[WOOSTER]["lifetime_revenue"] = revenue
    account = crm.get(WOOSTER)
    crm.contacts = lambda: [{"account_id": WOOSTER, "name": "Jo Hale", "title": "Administrator", "is_active": True}]
    locations = load("locations")
    home = next(l for l in locations if normalize.street(l["street"]) == normalize.street(account["billing_street"]))
    home.update(street="9 New Rd", city="Dublin", state="OH", zip="43016", phone="(614) 555-0100",
                administrator="Jo Hale")
    go(store, crm, locations)
    assert not any(r["body"]["title"] == f"Create {home['name']}" for r in store.all())
    row = next(r for r in pending(store, "fix_details"))
    assert row["body"]["accounts"][0]["id"] == account["account_id"]
    assert ("Call" in row["body"]["advice"]) == call
    push(store, crm, row["id"])
    saved = crm.get(account["account_id"])
    assert (saved["billing_street"], saved["billing_zip"], saved["phone"]) == ("9 New Rd", "43016", "(614) 555-0100")


def test_a_customer_who_left_can_be_archived(store, crm):
    go(store, crm)
    row = about(store, "No longer on the website: Bellhaven of Coldwater")
    values = sync.planned(row["body"])
    assert app.save_typed(store, {row["id"]: {**values, "status": "Deleted"}})
    assert app.save_typed(store, {row["id"]: {**values, "status": "Inactive"}}) == []
    push(store, crm, row["id"])
    saved = crm.get("0016PVXH4B25HWR7QE")
    assert (saved["status"], saved["name"], saved["parent_id"]) == ("Inactive", "Bellhaven of Coldwater", BELLHAVEN)


# ---------- match types and ownership ----------

def test_every_location_gets_a_plain_match_type(store, crm):
    results = {m["location"]: m["result"] for m in go(store, crm)["matches"]}
    assert results["Bellhaven of Batavia"] == "No CRM account"
    assert results["Bellhaven of Tiffin"] == "Match, needs a fix: wrong parent, billing rule applies"
    assert results["Bellhaven of Kettering"] == "Match, needs a fix: wrong parent, old name, duplicate accounts"
    assert results["Bellhaven Crossings of Lima"].startswith("Match, needs a fix: wrong parent")


def test_owner_needs_more_than_an_address(store, crm):
    go(store, crm)
    moves = {r["body"]["title"]: r["body"]["owner"]["verified"] for r in pending(store, "reparent")}
    assert len(moves) == 4
    assert [t for t, ok in moves.items() if not ok] == [t for t in moves if "Kettering" in t]
    assert all(r["body"]["owner"]["verified"] for r in pending(store, "chow"))


def test_nobody_chases_an_account_that_is_not_a_current_client(store, crm):
    go(store, crm)
    steps = lambda text: about(store, text)["body"]["owner"]["steps"]
    assert steps("website: Bellhaven of Coldwater") == steps("Move to Bellhaven: Kettering") == "gone"
    assert steps("Bellhaven of Tiffin") == steps("Lima") == "owner"
    owes = {**crm.get(COLDWATER), "status": "Inactive", "outstanding_ar": 5}
    assert ownership.check(owes, [])["steps"] == "archive"  # open AR always goes to billing


def test_accounts_with_no_parent_and_no_bellhaven_link_are_left_alone(store, crm):
    unlisted = go(store, crm)["unlisted"]
    alone = {u["account_id"] for u in unlisted if u["result"].startswith("No parent")}
    before = {i: crm.get(i) for i in alone}
    assert len(alone) == 18
    push_all(store, crm)
    assert before == {i: crm.get(i) for i in alone}


# ---------- views ----------

def test_views_sort_by_percent_or_show_parent_plus_two(store, crm):
    go(store, crm)
    percents = lambda view: [sync.with_edits(r)["score"] for r in app.waiting(store.all(), view)]
    assert percents("low") == sorted(percents("low"))
    assert percents("high") == sorted(percents("low"), reverse=True)
    matched = app.waiting(store.all(), "match")
    assert 0 < len(matched) < 25
    # A wrong parent, a missing account or a preserved account is never in this view.
    assert not {r["body"]["kind"] for r in matched} & {"reparent", "create", "chow", "chow_link", "review"}


def test_well_matched_needs_the_parent_and_two_details():
    yes = dict.fromkeys(veracity.WEIGHTS, True)
    assert veracity.well_matched({**yes, "name": False})
    assert not veracity.well_matched({**yes, "parent": False})
    assert not veracity.well_matched({**yes, "name": False, "care": False})


def test_a_view_sends_only_what_it_shows(store, crm):
    go(store, crm)
    html = app.render_page(store, view="match")
    shown = {r["id"] for r in app.waiting(store.all(), "match")}
    assert html.count('name="id"') == len(shown) == html.count('name="only"')
