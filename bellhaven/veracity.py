"""Active, Needs Review or Duplicate: the CRM status each item ends up with, in plain words."""
from . import normalize as norm

LABELS = {"parent": "Parent", "name": "Name", "address": "Address", "care": "Care", "phone": "Phone"}
FIELDS = {"parent": ["parent_id"], "name": ["name"], "care": ["care_type"], "phone": ["phone"],
          "address": ["billing_street", "billing_city", "billing_state", "billing_zip"]}

ACTIVE, REVIEW, DUPLICATE = "Active", "Needs Review", "Duplicate"


def agreement(location, account):
    """Which parent and child values are the same in both systems."""
    different = norm.differences(location, account)
    out = {v: v not in different for v in LABELS}
    out["phone"] = bool(location["phone"]) and norm.phone(location["phone"]) == norm.phone(account["phone"])
    return out


def label(proposal):
    """(label, reason): the status the account has after the sync."""
    statuses = {op["fields"].get("status") for op in proposal["ops"]}
    if "Needs Review" in statuses:
        return REVIEW, "Not on the website" if not proposal.get("website") else "Has open AR"
    if proposal["kind"] == "duplicate" and "Inactive" in statuses:
        return DUPLICATE, "Closed in the CRM (Inactive)"
    return ACTIVE, ""
