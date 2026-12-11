"""Active, Look into this or Duplicate: one plain label per item, from what the website and the CRM say.

To change when an item needs a person, edit OUTDATED.
"""
from . import normalize as norm

LABELS = {"parent": "Parent", "name": "Name", "address": "Address", "care": "Care", "phone": "Phone"}
FIELDS = {"parent": ["parent_id"], "name": ["name"], "care": ["care_type"], "phone": ["phone"],
          "address": ["billing_street", "billing_city", "billing_state", "billing_zip"]}

ACTIVE, LOOK, DUPLICATE = "Active", "Look into this", "Duplicate"
OUTDATED = 3  # this many of the 5 parent and child values out of date means a person should look


def agreement(location, account):
    """Which parent and child values are the same in both systems."""
    different = norm.differences(location, account)
    out = {v: v not in different for v in LABELS}
    out["phone"] = bool(location["phone"]) and norm.phone(location["phone"]) == norm.phone(account["phone"])
    return out


def label(proposal):
    """(label, reason). Most items still match on most values, so they stay Active."""
    statuses = {op["fields"].get("status") for op in proposal["ops"]}
    if not proposal.get("website"):
        return LOOK, "Not on the website"
    if proposal["kind"] == "create":
        return LOOK, "Not in the CRM"
    if "Needs Review" in statuses:
        return LOOK, "Needs Review"
    if proposal["kind"] == "duplicate" and "Inactive" in statuses:
        return DUPLICATE, "Closed in the CRM (Inactive)"
    outdated = [LABELS[v].lower() for v, same in proposal.get("agrees", {}).items() if not same]
    if len(outdated) >= OUTDATED:
        return LOOK, "Out of date: " + ", ".join(outdated)
    return ACTIVE, ""
