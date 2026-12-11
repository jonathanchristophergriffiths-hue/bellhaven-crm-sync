"""Who does this account belong to? The evidence the CRM has, and the steps for a person.

Used when the website and the CRM name different parents, and when a Bellhaven account
is no longer on the website. This sandbox has no created date or last-used date, so
revenue stands for past use, and open AR and contacts stand for use now.
"""

OWNER_STEPS = [
    "Look at when the account was created and who its parent was then. In Salesforce that is Created Date and Account History.",
    "Compare past and now: who paid the past invoices, and who is being billed or booking today?",
    "If that does not settle it, call the facility and ask who owns it and since when.",
    "If Bellhaven owns it, sync the change. The billing rule decides whether the account moves or a new one is created.",
    "If someone else owns it, or nobody can say, click Leave out so the parent stays as it is.",
]
ARCHIVE_STEPS = [
    "The app looks for the same name with two matching past details (address, phone, administrator or care). "
    "If it finds one, the customer moved, and the account is updated instead.",
    "Current client (has revenue or open AR): call and ask if their address or phone changed.",
    "Not a current client: if they left, click Edit and set Status to Archive. The name, parent and history stay, so they can be found if they come back.",
    "If a new owner turns up, link this account to theirs. The billing rule decides how.",
    "Never archive an account with open AR. Send it to billing first.",
]


def check(account, people, signals=None):
    """The evidence as rows, plus a verdict. `signals` is what agrees with the website,
    or None when the website does not list this account."""
    revenue, owed = float(account.get("lifetime_revenue") or 0), float(account.get("outstanding_ar") or 0)
    names = ", ".join(c["name"] for c in people if c.get("is_active", True)) or "none"
    proof = [label for key, label in (("street", "address"), ("name", "name"), ("phone", "phone"),
                                      ("administrator", "administrator")) if signals and signals[key]]
    # An address alone can outlive an owner. A second matching detail ties this account to Bellhaven.
    verified = len(proof) > 1
    if signals is None:
        verdict = "Owner not found: no other account has its address"
    elif verified:
        verdict = f"Owner supported: the {' and '.join([', '.join(proof[:-1]), proof[-1]])} agree with the Bellhaven website."
    else:
        verdict = f"Check the owner first: only the {proof[0] if proof else 'city'} agrees with the website."
    return {"verified": verified, "verdict": verdict, "steps": "archive" if signals is None else "owner", "rows": [
        ["In the past", f"${revenue:,.0f} revenue" if revenue else "No revenue, so it was never billed"],
        ["Now", f"${owed:,.0f} open AR. Contacts: {names}"],
    ]}
