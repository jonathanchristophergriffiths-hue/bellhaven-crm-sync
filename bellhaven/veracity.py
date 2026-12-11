"""How likely each value is to be true, from how much the website and the CRM agree.

These are rule-based scores for putting the least certain items first. They are not
measured probabilities. To change how much a variable counts, edit WEIGHTS.
"""
from . import normalize as norm

WEIGHTS = {"parent": 40, "address": 25, "name": 20, "care": 10, "phone": 5}  # the parent counts most
LABELS = {"parent": "Parent", "name": "Name", "address": "Address", "care": "Care", "phone": "Phone"}
FIELDS = {"parent": ["parent_id"], "name": ["name"], "care": ["care_type"], "phone": ["phone"],
          "address": ["billing_street", "billing_city", "billing_state", "billing_zip"]}

BY_HAND = 90       # typed in by a person
PO_BOX = 50        # the PO box and the street address could both be right
NOT_LISTED = 25    # the website no longer backs this parent


def agreement(location, account):
    """Which variables are the same in both systems."""
    different = norm.differences(location, account)
    out = {v: v not in different for v in WEIGHTS}
    out["phone"] = bool(location["phone"]) and norm.phone(location["phone"]) == norm.phone(account["phone"])
    return out


def well_matched(agrees):
    """The parent and at least two of name, address and care are the same in both systems."""
    return agrees["parent"] and sum(agrees[v] for v in ("name", "address", "care")) >= 2


def score(agrees, caps=None):
    """Percent for each variable. The more that matches, the higher every score gets.

    A value both systems share:    80 to 99
    A value they disagree on:      50 to 90
    """
    support = sum(WEIGHTS[v] for v, same in agrees.items() if same) / sum(WEIGHTS.values())
    scores = {v: round(80 + 19 * support) if same else round(50 + 40 * support) for v, same in agrees.items()}
    return {v: min(s, (caps or {}).get(v, 100)) for v, s in scores.items()}


def overall(scores, at_stake):
    """One number for the whole item: its weakest value that would be written.
    If no value changes (a link or a status), the weighted average."""
    if at_stake:
        return min(scores[v] for v in at_stake)
    return round(sum(scores[v] * WEIGHTS[v] for v in scores) / sum(WEIGHTS.values()))
