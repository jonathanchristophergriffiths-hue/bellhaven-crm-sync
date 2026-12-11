"""How each field behaves: what it depends on, and how likely it is to change.

To change a rule, edit this table. Everything else reads from it.

    tied     Always follows another field. A zip belongs to its address, so it is never
             changed by guesswork and always travels with the street.
    steady   Usually stays the same. A change needs evidence.
    sometimes  Sometimes changes, for example when a facility is sold. The billing rule decides how.
    changes  Expected to change, for example when a customer moves.
"""
import re

FIELDS = {  # field: (label, how it behaves, what it depends on)
    "name": ("Name", "steady", ""),
    "care_type": ("Care type", "steady", ""),
    "parent_id": ("Parent", "sometimes", "the billing rule"),
    "billing_street": ("Street", "changes", ""),
    "billing_city": ("City", "tied", "billing_street"),
    "billing_state": ("State", "tied", "billing_street"),
    "billing_zip": ("Zip", "tied", "billing_street"),
    "phone": ("Phone", "changes", ""),
}
MEANING = {"tied": "Always follows its address", "steady": "Usually stays the same", "sometimes": "Sometimes changes", "changes": "Can change often"}
def tied_to(field):
    return [f for f, (_, behavior, base) in FIELDS.items() if behavior == "tied" and base == field]


def broken(fields):
    """Plain text if a change splits fields that belong together, or "" if it is fine."""
    for base in fields:
        missing = [FIELDS[f][0].lower() for f in tied_to(base) if not fields.get(f)]
        if missing:
            return f"A new {FIELDS[base][0].lower()} needs its own {', '.join(missing)}."
    return ""


def clean(fields):
    """Check and tidy values a person typed. Raises ValueError with a plain message."""
    fields = {f: " ".join(str(v).split()) for f, v in fields.items()}
    if "billing_state" in fields:
        fields["billing_state"] = fields["billing_state"].upper()
        if not re.fullmatch(r"[A-Z]{2}", fields["billing_state"]):
            raise ValueError("State should be two letters, like OH.")
    if "billing_zip" in fields and not re.fullmatch(r"\d{5}", fields["billing_zip"]):
        raise ValueError("Zip should be five digits.")
    if "phone" in fields:
        digits = re.sub(r"\D", "", fields["phone"])
        if len(digits) != 10:
            raise ValueError("Phone should have ten digits.")
        fields["phone"] = f"({digits[:3]}) {digits[3:6]}-{digits[6:]}"
    for field, value in fields.items():
        if not value:
            raise ValueError(f"{FIELDS[field][0]} cannot be blank.")
    return fields
