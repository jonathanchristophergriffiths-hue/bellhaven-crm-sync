"""How likely an item is to be right, from how much the website and the CRM agree.

These are rule-based scores for putting the least certain items first. They are not
measured probabilities. To change how much a variable counts, edit WEIGHTS.
"""
from . import normalize as norm

WEIGHTS = {"parent": 40, "address": 25, "name": 20, "care": 10, "phone": 5}  # the parent counts most
LABELS = {"parent": "Parent", "name": "Name", "address": "Address", "care": "Care", "phone": "Phone"}
FIELDS = {"parent": ["parent_id"], "name": ["name"], "care": ["care_type"], "phone": ["phone"],
          "address": ["billing_street", "billing_city", "billing_state", "billing_zip"]}

# How much of its weight a value earns
FROM_WEBSITE = 0.9  # the website or a person supplied it, and the CRM had nothing to compare
REPLACED = 0.75     # the website and the CRM disagree

# The highest percent an item can get when something important is unclear
OWNER_NOT_FOUND = 30
PO_BOX = 50         # the PO box and the street address could both be right
CHECK_OWNER = 60    # only the address ties the account to Bellhaven
NEVER_CERTAIN = 90


def agreement(location, account):
    """Which variables are the same in both systems."""
    different = norm.differences(location, account)
    out = {v: v not in different for v in WEIGHTS}
    out["phone"] = bool(location["phone"]) and norm.phone(location["phone"]) == norm.phone(account["phone"])
    return out


def well_matched(agrees):
    """The parent and at least two of name, address and care are the same in both systems."""
    return agrees["parent"] and sum(agrees[v] for v in ("name", "address", "care")) >= 2


def percent(credits, cap=NEVER_CERTAIN):
    """One percent for the whole item, rounded to the nearest 10. Good data from the website
    scores high even when the CRM has no account yet. An owner nobody can find scores low."""
    earned = 100 * sum(WEIGHTS[v] * credit for v, credit in credits.items()) / sum(WEIGHTS.values())
    return min(int(earned / 10 + 0.5) * 10, cap)
