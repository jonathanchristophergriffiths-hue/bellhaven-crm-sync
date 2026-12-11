"""Link website communities to CRM accounts and propose fixes. Pure logic, no I/O.

How a match is made, strongest first:
  1. Same building: same normalized street and state, plus the same zip or city.
  2. Same name in the same city. Streets and phones can change, so a difference there is
     shown to the reviewer instead of creating a second account.
A shared name in another city is never a match ("Amberly Manor" also exists in Colorado).
"""
import hashlib
import json
from collections import defaultdict
from datetime import date, datetime

from . import normalize as norm
from . import ownership, veracity

# Fields compared again right before writing. If any changed, the write is refused.
WATCHED = ["name", "parent_id", "care_type", "phone", "billing_street", "billing_city", "billing_state",
           "billing_zip", "status",
           "lifetime_revenue", "outstanding_ar", "chow_current_account", "duplicate_of_account"]


def money(account, field):
    return float(account.get(field) or 0)


def billing_locked(account):
    """The billing SOP, in one place.

    True:  revenue history AND open AR. Never change the parent. Leave the account as it is,
           create a new one under the correct parent, and link the old one to it (CHOW).
    False: no revenue history, or no open AR. Move the existing account directly.
    """
    return money(account, "lifetime_revenue") > 0 and money(account, "outstanding_ar") > 0


def settled(account):
    """Already resolved as a duplicate or a change of ownership."""
    return bool(account.get("duplicate_of_account") or account.get("chow_current_account"))


# ---------- comparing one location with one account ----------

def signals(location, account, contacts):
    people = {c["name"].lower() for c in contacts if c.get("is_active", True)}
    same_place = norm.place(location["city"], location["state"]) == norm.place(
        account["billing_city"], account["billing_state"])
    return {
        "street": norm.street(location["street"]) == norm.street(account["billing_street"]),
        "zip": norm.zip5(location["zip"]) == norm.zip5(account["billing_zip"]),
        "city": same_place,
        "state": location["state"] == account["billing_state"],
        "name": norm.name(location["name"]) == norm.name(account["name"]),
        "phone": bool(location["phone"]) and norm.phone(location["phone"]) == norm.phone(account["phone"]),
        "administrator": bool(location["administrator"]) and location["administrator"].lower() in people,
    }


def is_match(s, account):
    if s["street"] and s["state"] and (s["zip"] or s["city"]):
        return True
    # A customer can change street and phone at once, so the same name in the same city is
    # still that customer's account. The difference is shown to the reviewer.
    return s["name"] and s["city"]


def evidence(location, account, contacts):
    s = signals(location, account, contacts)
    people = ", ".join(f"{c['name']} ({c['title']})" for c in contacts) or "no contacts"
    care = norm.care(location["care"])
    row = lambda label, site, crm, ok: {"label": label, "site": site, "crm": crm, "ok": ok}
    return [
        row("Name", location["name"], account["name"], s["name"]),
        row("Street", location["street"], account["billing_street"], s["street"]),
        row("City, state", f"{location['city']}, {location['state']}",
            f"{account['billing_city']}, {account['billing_state']}", s["city"]),
        row("Zip", location["zip"], account["billing_zip"], s["zip"]),
        row("Phone", location["phone"], account["phone"], s["phone"]),
        row("Administrator", location["administrator"], people, s["administrator"]),
        row("Care", ", ".join(location["care"]), account["care_type"], account["care_type"] in care),
    ]


def find_moved(location, accounts, contacts):
    """The same customer after a move: the same name and at least two past details that did not change."""
    found = []
    for a in accounts:
        s = signals(location, a, contacts[a["account_id"]])
        same = [s["street"], s["phone"], s["administrator"], a["care_type"] in norm.care(location["care"])]
        if s["name"] and sum(same) >= 2:
            found.append(a)
    return found if len(found) == 1 else []  # two possible customers is a guess, so neither is used


# ---------- building proposals ----------

CALL = "Current client. Call and ask if their address or phone changed before syncing."

FIX_LABELS = {"parent_id": "wrong parent", "name": "old name", "billing_street": "address", "billing_zip": "zip",
              "care_type": "care type", "phone": "phone"}


def _proposal(kind, title, why, confidence, ops, key, accounts=(), location=None,
              contacts=None, depends_on=None, advice="", agrees=None, credit=veracity.REPLACED,
              cap=veracity.NEVER_CERTAIN, owner=None):
    # The id comes from the decision itself, not from the evidence, so a decided
    # item keeps its id on every later run and is never proposed again.
    digest = hashlib.sha256(json.dumps([kind, *key]).encode()).hexdigest()[:16]
    contacts = contacts or {}
    if agrees is None:
        agrees = veracity.agreement(location, accounts[0]) if location and accounts else dict.fromkeys(veracity.WEIGHTS, False)
    credits = {v: 1 if same else credit for v, same in agrees.items()}
    written = {f for op in ops for f in op["fields"]}
    at_stake = [v for v in credits if not agrees[v] and written & set(veracity.FIELDS[v])]
    return {
        "credits": credits, "cap": cap, "at_stake": at_stake, "website": _website_values(location),
        "id": digest, "kind": kind, "title": title, "why": why, "confidence": confidence,
        "advice": advice, "owner": owner, "ops": ops, "depends_on": depends_on,
        "source_url": location["url"] if location else "",
        "accounts": [{
            "id": a["account_id"], "name": a["name"], "parent": a["parent_name"] or "(none)",
            "status": a["status"], "revenue": money(a, "lifetime_revenue"), "ar": money(a, "outstanding_ar"),
            "evidence": evidence(location, a, contacts.get(a["account_id"], [])) if location else [],
        } for a in accounts],
    }


def _website_values(location):
    if not location:
        return {}
    return {"parent": location["parent"], "name": location["name"], "care": ", ".join(location["care"]),
            "address": f"{location['street']}, {location['city']}, {location['state']} {location['zip']}",
            "phone": location["phone"]}


def _patch(account, changes, note=""):
    fields = dict(changes)
    if note:
        fields["note"] = "\n".join(filter(None, [account.get("note"), note]))
    return {"action": "update", "account_id": account["account_id"], "fields": fields,
            "before": {f: account.get(f) for f in changes},
            "expect": {f: account.get(f) for f in WATCHED}}


def _create(location, parent, note):
    care = norm.care(location["care"])
    return {"action": "create", "fields": {
        "name": location["name"], "parent_id": parent["account_id"],
        "billing_street": location["street"], "billing_city": location["city"],
        "billing_state": location["state"], "billing_zip": location["zip"],
        "care_type": care[0] if care else "", "status": "Active",
        "phone": location["phone"], "note": note}}


def _rank(location, contacts, parent):
    """Sort key for choosing which duplicate survives. Highest wins."""
    def key(account):
        s = signals(location, account, contacts.get(account["account_id"], []))
        return (account["status"] == "Active",
                account["parent_id"] == parent["account_id"],
                money(account, "lifetime_revenue") > 0,
                s["phone"] + s["administrator"] + s["name"],
                len(contacts.get(account["account_id"], [])),
                bool(account["parent_id"]))
    return key


def _why_kept(location, extra, keeper, parent, contacts):
    """Name the first ranking rule that separated the two accounts."""
    labels = ["it is active", "it is already under Bellhaven", "it has revenue history",
              "more of its phone, administrator and name agree with the website",
              "it has more contacts", "it already has a parent account"]
    rank = _rank(location, contacts, parent)
    for label, kept, lost in zip(labels, rank(keeper), rank(extra)):
        if kept != lost:
            return f"That one is kept because {label}."
    return "Tie-break: both were equally good, so the lowest id is kept."


def _when(text):
    """A time from the CRM ("2026-12-11 17:02:19Z") or from this app ("2026-12-11 17:10:05 UTC"), or None."""
    text = str(text or "").replace("T", " ").replace("Z", "").replace(" UTC", "").strip()
    for shape, size in (("%Y-%m-%d %H:%M:%S", 19), ("%Y-%m-%d %H:%M", 16)):
        try:
            return datetime.strptime(text[:size], shape)
        except ValueError:
            pass
    return None


def newest(label, website_value, crm_value, website_seen, crm_updated):
    """For a value that can change: the newest confirmed record wins. Returns (website wins, plain line).
    The website's date is when the daily check first saw this value. The CRM's is the account's last update."""
    seen, updated = _when(website_seen), _when(crm_updated)
    stamp = lambda moment: moment.strftime("%b %d %H:%M UTC")
    if seen and updated and updated > seen:
        return False, (f"{label}: the CRM's {crm_value} is newer (CRM updated {stamp(updated)}, website's "
                       f"{website_value} first seen {stamp(seen)}). The CRM is kept. The website is out of date.")
    if seen and updated:
        return True, (f"{label}: the website's {website_value} is the newest record "
                      f"(first seen {stamp(seen)}, CRM last updated {stamp(updated)}).")
    return True, f"{label}: no dates to compare, so the website's {website_value} is used."


def _short(parent_name):
    return (parent_name or "no parent").replace(" (Parent Account)", "")


def _place_key(location):
    return [norm.street(location["street"]), location["state"], location["zip"]]


def _propose_create(location, accounts, parent, contacts):
    near = [a for a in accounts if norm.name(a["name"]) == norm.name(location["name"])
            or norm.place(a["billing_city"], a["billing_state"]) == norm.place(location["city"], location["state"])]
    why = ["Not in the CRM: no account at this address, and none with this name in this city."]
    for a in near:
        why.append(f"Ruled out: {a['name']} in {a['billing_city']}, {a['billing_state']}. Different building.")
    return _proposal(
        "create", f"Create {location['name']}", why, "Medium" if near else "High",
        [_create(location, parent, f"Created from the Bellhaven website: {location['url']}")],
        _place_key(location), near, location, contacts, agrees=dict.fromkeys(veracity.WEIGHTS, False),
        credit=veracity.FROM_WEBSITE)


def _website_address(location):
    """The whole address, because city, state and zip always follow the street (see rules.py)."""
    return {"billing_street": location["street"], "billing_city": location["city"],
            "billing_state": location["state"], "billing_zip": location["zip"]}


def _owner(location, account, contacts):
    people = contacts.get(account["account_id"], [])
    return ownership.check(account, people, signals(location, account, people))


def _propose_fix(location, account, parent, contacts, tied, moved=False, seen=None, notices=None):
    """Parent, name and zip fixes for the surviving account. Returns proposals."""
    out, changes, why, notes = [], {}, [], []
    new_address = norm.street(account["billing_street"]) != norm.street(location["street"]) \
        and not norm.is_po_box(account["billing_street"])
    if moved:
        why.append("The name and at least two past details still match, so this is the same customer in a new place.")
    if location["phone"] and norm.phone(account["phone"]) != norm.phone(location["phone"]):
        website_wins, line = newest("Phone", location["phone"], account["phone"], seen, account.get("updated_at"))
        if website_wins:
            changes["phone"] = location["phone"]
            why.append(line)
        elif notices is not None:
            notices.append(f"{location['name']}: {line}")
    if account["parent_id"] != parent["account_id"]:
        changes["parent_id"] = parent["account_id"]
        was = account["parent_name"] or "no parent"
        why.append("Billing rule: not both revenue and open AR, so it can move.")
        notes.append(f"Moved to Bellhaven from {was}.")
    if norm.name(account["name"]) != norm.name(location["name"]):
        changes["name"] = location["name"]
        notes.append(f"Formerly {account['name']}.")
    if norm.zip5(account["billing_zip"]) != norm.zip5(location["zip"]):
        changes["billing_zip"] = location["zip"]
        why.append("A zip always follows its address, so a mismatch is an error.")
        notes.append(f"Zip corrected from {account['billing_zip']}.")
    if new_address:
        changes.update(_website_address(location))
    if norm.place(account["billing_city"], account["billing_state"]) != norm.place(location["city"], location["state"]):
        changes["billing_city"] = location["city"]
    care = norm.care(location["care"])
    if account["care_type"] not in care:
        changes["care_type"] = care[0]
    if tied:
        why.append("Tie-break: the duplicates were equally good.")
    if changes:
        kind = "reparent" if "parent_id" in changes else "rename" if "name" in changes \
            else "fix_zip" if "billing_zip" in changes and "billing_street" not in changes else "fix_details"
        owner = _owner(location, account, contacts) if "parent_id" in changes else None
        if owner and not owner["verified"]:
            notes.append(ownership.RECHECK)  # the light queue: easy to find in the CRM later
        verb = {"reparent": "Move to Bellhaven", "rename": "Rename", "fix_zip": "Fix zip",
                "fix_details": "Fix details"}[kind]
        out.append(_proposal(
            kind, f"{verb}: {account['name']}" + (f" → {location['name']}" if "name" in changes else ""),
            why, "Medium" if tied else "High", [_patch(account, changes, " ".join(notes))],
            [account["account_id"], sorted(changes.items())], [account], location, contacts,
            owner=owner, advice=CALL if new_address and ownership.current_client(account) else "",
            cap=veracity.CHECK_OWNER if tied or (owner and not owner["verified"]) else veracity.NEVER_CERTAIN))
    if norm.is_po_box(account["billing_street"]):
        out.append(_proposal(
            "address", f"Replace PO box with street address: {account['name']}",
            ["A PO box can be where invoices are meant to go, so the website cannot prove it is wrong."],
            "Low", [_patch(account, _website_address(location))],
            [account["account_id"], location["street"]], [account], location, contacts,
            advice="Suggest leaving this out unless billing confirms the PO box is out of date.",
            cap=veracity.PO_BOX))
    return out


def _propose_chow(location, account, parent, contacts):
    return _proposal(
        "chow", f"Change of ownership: {account['name']}",
        ["Billing rule: revenue and open AR, so the old account stays and links to a new one under Bellhaven."],
        "High",
        [_create(location, parent, f"Change of ownership. Billing history stays on {account['account_id']}."),
         _patch(account, {"chow_current_account": "$NEW_ID"})],
        [account["account_id"], _place_key(location)], [account], location, contacts,
        owner=_owner(location, account, contacts))


def _propose_extra(location, extra, keeper, parent, contacts, depends_on):
    """A second account at the same building as the surviving account."""
    if billing_locked(extra) and extra["parent_id"] != parent["account_id"]:
        return _proposal(
            "chow_link", f"Link old account to current one: {extra['name']}",
            ["Same building as the Bellhaven account, with revenue and open AR, so it is preserved untouched."],
            "High", [_patch(extra, {"chow_current_account": keeper["account_id"]})],
            [extra["account_id"], keeper["account_id"]], [extra, keeper], location, contacts, depends_on)
    if billing_locked(extra):
        return _proposal(
            "review", f"Duplicate with open AR: {extra['name']}",
            ["Looks like a duplicate, but it still has open AR. Billing should decide before it is closed."],
            "Medium", [_patch(extra, {"status": "Needs Review"},
                              f"Possible duplicate of {keeper['account_id']}. Has open AR.")],
            [extra["account_id"], keeper["account_id"]], [extra, keeper], location, contacts, depends_on)
    return _proposal(
        "duplicate", f"Duplicate: {extra['name']} ({_short(extra['parent_name'])})",
        [f"Same building as {keeper['name']}. {_why_kept(location, extra, keeper, parent, contacts)}"],
        "Medium" if depends_on else "High",
        [_patch(extra, {"duplicate_of_account": keeper["account_id"], "status": "Inactive"},
                f"Duplicate of {keeper['account_id']} (same building).")],
        [extra["account_id"], keeper["account_id"]], [extra, keeper], location, contacts, depends_on)


def _propose_departed(account, accounts, contacts):
    """An account under Bellhaven that the website no longer lists."""
    successor = next((a for a in accounts if a is not account and a["status"] == "Active" and not settled(a)
                      and a["parent_id"] and a["parent_id"] != account["parent_id"]
                      and norm.street(a["billing_street"]) == norm.street(account["billing_street"])
                      and a["billing_state"] == account["billing_state"]
                      and norm.zip5(a["billing_zip"]) == norm.zip5(account["billing_zip"])), None)
    client = ownership.current_client(account)
    if successor is None:
        same_phone = [a["name"] for a in accounts if a is not account and norm.phone(account["phone"])
                      and norm.phone(a["phone"]) == norm.phone(account["phone"])]
        return _proposal(
            "review", f"No longer on the website: {account['name']}",
            ([f"Its phone is also on {', '.join(same_phone)}. Check there first."] if same_phone else []),
            "Medium", [_patch(account, {"status": "Needs Review"},
                              "Not listed on the Bellhaven website. " + (
                                  "Call to confirm the address, phone and owner." if client
                                  else "Not a current client. Archive if they left."))],
            [account["account_id"]], [account], cap=veracity.OWNER_NOT_FOUND,
            owner=ownership.check(account, contacts.get(account["account_id"], [])),
            advice=CALL if client else "If this customer left, click Edit and archive them, so we can pull up their name if they come back.")
    different = norm.differences({"parent": successor["parent_name"], "name": successor["name"],
                                  "street": successor["billing_street"], "city": successor["billing_city"],
                                  "state": successor["billing_state"], "zip": successor["billing_zip"],
                                  "care": [successor["care_type"]]}, account)
    same = {v: v not in different for v in veracity.WEIGHTS}
    same["phone"] = norm.phone(successor["phone"]) == norm.phone(account["phone"])
    sold = f"Sold: {successor['name']} ({_short(successor['parent_name'])}) is active at this address."
    if billing_locked(account):
        return _proposal(
            "chow_link", f"Sold: {account['name']} → {successor['name']}",
            [sold, "Billing rule: revenue and open AR, so it keeps its parent and links to that account."],
            "High", [_patch(account, {"chow_current_account": successor["account_id"]})],
            [account["account_id"], successor["account_id"]], [account, successor], agrees=same)
    return _proposal(
        "duplicate", f"Sold: {account['name']} → {successor['name']}",
        [sold, "No open AR, so this copy is closed in favor of that account."],
        "High", [_patch(account, {"duplicate_of_account": successor["account_id"], "status": "Inactive"},
                        f"Facility is now {successor['account_id']} under {successor['parent_name']}.")],
        [account["account_id"], successor["account_id"]], [account, successor], agrees=same)


def build(locations, accounts, contact_rows, parent_name, website_seen=None):
    """Return {"proposals": [...], "matches": [...], "warnings": [...]}.
    website_seen: {location url: when the daily check first saw its current phone}."""
    website_seen = website_seen or {}
    parents = [a for a in accounts if a["name"] == parent_name and not a["parent_id"]]
    if len(parents) != 1:
        raise ValueError(f"Expected one parent account named {parent_name!r}, found {len(parents)}.")
    parent = parents[0]
    contacts = defaultdict(list)
    for c in contact_rows:
        contacts[c["account_id"]].append(c)

    facilities = [a for a in accounts if not a["name"].endswith("(Parent Account)")]
    open_accounts = [a for a in facilities if not settled(a)]
    proposals, matches, warnings, used = [], [], [], {}

    for location in locations:
        if norm.parent(location["parent"]) != norm.parent(parent_name):
            raise ValueError(f"{location['name']} is listed under {location['parent']!r}, not {parent_name!r}.")
        found = [a for a in open_accounts
                 if is_match(signals(location, a, contacts[a["account_id"]]), a)]
        for a in found:
            if a["account_id"] in used:
                raise ValueError(f"{a['name']} ({a['account_id']}) matches both {used[a['account_id']]} and "
                                 f"{location['name']}. Fix the data first so they are not mixed up.")
            used[a["account_id"]] = location["name"]
        moved = False
        if not found:
            found = find_moved(location, [
                a for a in open_accounts if a["parent_id"] == parent["account_id"] and a["account_id"] not in used
                and not any(is_match(signals(l, a, contacts[a["account_id"]]), a) for l in locations)], contacts)
            moved = bool(found)
            used.update({a["account_id"]: location["name"] for a in found})

        if not found:
            proposals.append(_propose_create(location, facilities, parent, contacts))
            matches.append({"location": location["name"], "url": location["url"], "account_id": "",
                            "account": "", "differences": [], "result": "No CRM account"})
            continue

        movable = [a for a in found if a["parent_id"] == parent["account_id"] or not billing_locked(a)]
        depends_on = None
        if movable:
            rank = _rank(location, contacts, parent)
            # Lowest id breaks a tie, so every run picks the same account.
            keeper = max(sorted(movable, key=lambda a: a["account_id"]), key=rank)
            tied = any(a is not keeper and rank(a) == rank(keeper) for a in movable)
            fixes = _propose_fix(location, keeper, parent, contacts, tied, moved,
                                 website_seen.get(location["url"]), warnings)
            proposals += fixes
            if fixes and fixes[0]["kind"] == "reparent":
                depends_on = fixes[0]["id"]
            for extra in found:
                if extra is not keeper:
                    proposals.append(_propose_extra(location, extra, keeper, parent, contacts, depends_on))
            if keeper["status"] != "Active":
                warnings.append(f"{location['name']} is on the website, but its CRM account "
                                f"{keeper['account_id']} is {keeper['status']}.")
            problems = [label for key, label in FIX_LABELS.items()
                        if any(key in op["fields"] for p in fixes for op in p["ops"])]
            if len(found) > 1:
                problems.append("duplicate accounts")
            result = f"Match, needs a fix: {', '.join(problems)}" if problems else "Confident match"
        else:
            keeper = max(sorted(found, key=lambda a: a["account_id"]),
                         key=lambda a: money(a, "outstanding_ar"))
            proposals.append(_propose_chow(location, keeper, parent, contacts))
            if len(found) > 1:
                warnings.append(f"{location['name']}: several accounts with open AR. Only {keeper['account_id']} "
                                "is proposed now. The rest are linked on the run after it is approved.")
            result = "Match, needs a fix: wrong parent, billing rule applies"
        matches.append({"location": location["name"], "url": location["url"],
                        "account_id": keeper["account_id"], "account": keeper["name"],
                        "differences": norm.differences(location, keeper), "result": result})

    unlisted = []
    for account in open_accounts:
        if account["account_id"] in used:
            continue
        if account["parent_id"] == parent["account_id"] and account["status"] == "Active":
            proposals.append(_propose_departed(account, facilities, contacts))
            unlisted.append({"account_id": account["account_id"], "account": account["name"],
                             "result": "Under Bellhaven, not on the website: "
                             + ("sold" if proposals[-1]["title"].startswith("Sold")
                                        else "call the client" if ownership.current_client(account) else "needs review")})
        elif not account["parent_id"]:
            # Nothing ties it to Bellhaven, so a Bellhaven check has no reason to change it.
            unlisted.append({"account_id": account["account_id"], "account": account["name"],
                             "result": "No parent, not on the website: no sign it is Bellhaven, left alone"})

    return {"proposals": proposals, "matches": matches, "unlisted": unlisted, "warnings": warnings}
