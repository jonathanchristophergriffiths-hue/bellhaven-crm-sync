"""Who does this account belong to? The evidence the CRM has, and the steps for a person.

Used when the website and the CRM name different parents, and when a Bellhaven account
is no longer on the website. This sandbox has no created date or last-used date, so
revenue stands for past use, and open AR and contacts stand for use now.
"""

GONE_STEPS = [  # not a current client, or the contact no longer works there
    "Do not look into it. No calls, and nothing goes to billing.",
    "Change only what you already know, such as what the website shows. Leave the rest as it is.",
    "The one exception is open AR. That always goes to billing.",
]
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
    "Call and ask if their address or phone changed.",
    "If they left, click Edit and set Status to Archive. The name, parent and history stay, so they can be found if they come back.",
    "If a new owner turns up, link this account to theirs. The billing rule decides how.",
    "Never archive an account with open AR. Send it to billing first.",
]


def current_client(account):
    """Active, and has paid us or owes us. The CRM has no better sign of who is a client today."""
    return account["status"] == "Active" and any(
        float(account.get(f) or 0) > 0 for f in ("lifetime_revenue", "outstanding_ar"))


def check(account, people, signals=None):
    """The evidence as rows, plus a verdict. `signals` is what agrees with the website,
    or None when the website does not list this account."""
    revenue, owed = float(account.get("lifetime_revenue") or 0), float(account.get("outstanding_ar") or 0)
    names = ", ".join(c["name"] for c in people if c.get("is_active", True)) or "none"
    proof = [label for key, label in (("street", "address"), ("name", "name"), ("phone", "phone"),
                                      ("administrator", "administrator")) if signals and signals[key]]
    # An address alone can outlive an owner. A second matching detail ties this account to Bellhaven.
    verified = len(proof) > 1
    # Nobody spends time on an account that is not a current client, unless it still owes money.
    steps = "gone" if not current_client(account) and owed <= 0 else "archive" if signals is None else "owner"
    if signals is None:
        verdict = "Owner not found: no other account has its address"
    elif verified:
        verdict = f"Owner supported: the {' and '.join([', '.join(proof[:-1]), proof[-1]])} agree with the Bellhaven website."
    else:
        only = f"nly the {proof[0] if proof else 'city'} agrees with the website."
        verdict = f"O{only}" if steps == "gone" else f"Check the owner first: o{only}"
    return {"verified": verified, "verdict": verdict, "steps": steps, "rows": [
        ["In the past", f"${revenue:,.0f} revenue" if revenue else "No revenue, so it was never billed"],
        ["Now", f"${owed:,.0f} open AR. Contacts: {names}"],
    ]}
