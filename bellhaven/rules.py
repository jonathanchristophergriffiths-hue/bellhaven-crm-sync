"""How each field behaves: what it depends on, and how likely it is to change.

To change a rule, edit this table. Everything else reads from it.

    tied     Always follows another field. A zip belongs to its address, so it is never
             changed by guesswork and always travels with the street.
    steady   Usually stays the same. A change needs evidence, such as a sale.
    changes  Expected to change. The customer can report it, and is asked about it twice a year.
"""
import re
from datetime import date, timedelta

FIELDS = {  # field: (label, how it behaves, what it depends on)
    "name": ("Name", "steady", ""),
    "care_type": ("Care type", "steady", ""),
    "parent_id": ("Parent", "steady", "the billing rule"),
    "billing_street": ("Street", "changes", ""),
    "billing_city": ("City", "tied", "billing_street"),
    "billing_state": ("State", "tied", "billing_street"),
    "billing_zip": ("Zip", "tied", "billing_street"),
    "phone": ("Phone", "changes", ""),
}
MEANING = {"tied": "Always follows its address", "steady": "Usually stays the same", "changes": "Can change often"}
CUSTOMER_CAN_CHANGE = [f for f, (_, behavior, _) in FIELDS.items() if behavior == "changes"]

CHECK_IN_DAYS = 182  # about six months
ONBOARDING_NOTE = ("Please keep your address and phone number up to date with us. If either one changes, "
                   "tell us right away so your account and invoices stay correct.")
CHECK_IN_NOTE = ("Are your address and phone number still the same? If anything changed, reply with the new "
                 "phone number, or the full new address including the zip code.")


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


def customer_update(form):
    """Turn what a customer reported into CRM fields. Blank means no change."""
    fields = {f: form[f] for f in FIELDS if form.get(f, "").strip()}
    address = [f for f in ("billing_street", *tied_to("billing_street")) if f in fields]
    if set(fields) - {"phone", *address}:
        raise ValueError("Only an address or phone number can be changed here.")
    if not fields:
        raise ValueError("Enter a new phone number or a new address.")
    if address and "billing_street" not in fields:
        raise ValueError("City, state and zip follow the street. Enter the full new address.")
    if broken(fields):
        raise ValueError(broken(fields))
    return clean(fields)


def check_in_due(account, confirmed_on):
    """The date to ask this customer again: six months after they last confirmed,
    or after the CRM record was last updated if they never have."""
    start = confirmed_on or (account.get("updated_at") or "")[:10]
    return date.fromisoformat(start) + timedelta(days=CHECK_IN_DAYS) if start else date.today()
