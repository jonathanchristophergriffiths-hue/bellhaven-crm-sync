"""The Contact details tab: customer updates and the six-month check-in list.

An update only joins the list here. It is written with the next Sync to CRM, like everything else.
"""
from datetime import date
from html import escape

from . import config, matcher, rules


class Invalid(ValueError):
    """Something in the form needs fixing."""


def customers(crm):
    """Active facilities under the parent, without old copies that were replaced."""
    accounts = crm.accounts()
    parents = {a["account_id"] for a in accounts if a["name"] == config.PARENT_NAME}
    return sorted((a for a in accounts if a["parent_id"] in parents and a["status"] == "Active"
                   and not matcher.settled(a)), key=lambda a: a["name"])


def find(crm, account_id):
    for account in customers(crm):
        if account["account_id"] == account_id:
            return account
    raise Invalid("Choose an active account from the list.")


def submit(store, crm, form):
    """Check a customer's update and queue it for review. Returns the proposal id."""
    account = find(crm, form.get("account_id", ""))
    told_by = " ".join(form.get("told_by", "").split())
    if not told_by:
        raise Invalid("Enter who told you about the change.")
    try:
        fields = rules.customer_update(form)
    except ValueError as error:
        raise Invalid(str(error)) from error
    if all(account.get(f) == value for f, value in fields.items()):
        raise Invalid("The CRM already has these details.")
    proposal = matcher.propose_contact_update(account, fields, told_by)
    if not store.add(proposal):
        raise Invalid("This same update was already entered today.")
    return proposal["id"]


def page(store, crm, form_key, form=None, error=""):
    form, rows, confirmed = form or {}, [], store.confirmed()
    accounts = customers(crm)
    key = f'<input type="hidden" name="key" value="{form_key}">'
    for due, a in sorted(((rules.check_in_due(a, confirmed.get(a["account_id"])), a) for a in accounts),
                         key=lambda pair: (pair[0], pair[1]["name"])):
        when = '<b class="diff">Ask now</b>' if due <= date.today() else f"{due:%b} {due.day}, {due.year}"
        rows.append(f'<tr><td>{escape(a["name"])}</td><td>{escape(a["billing_street"])}, {escape(a["billing_city"])}, '
                    f'{escape(a["billing_state"])} {escape(a["billing_zip"])}<br>{escape(a["phone"])}</td><td>{when}</td>'
                    f'<td><form method="post" action="/confirm">{key}<input type="hidden" name="account_id" '
                    f'value="{escape(a["account_id"])}"><button>Still correct</button></form></td></tr>')
    options = "".join(f'<option value="{escape(a["account_id"])}"{" selected" if a["account_id"] == form.get("account_id") else ""}>'
                      f'{escape(a["name"])}, {escape(a["billing_city"])}</option>' for a in accounts)
    box = lambda name, label: (f'<label class="field">{label}<input name="{name}" value="{escape(form.get(name, ""))}"></label>')
    return f"""
<h2>Customer reported a change</h2><div class="mute">Fill in only what changed. It joins the list and is written with the next Sync to CRM.</div>
<form class="card" method="post" action="/contact">{key}
{f'<div class="msg err" role="alert">{escape(error)}</div>' if error else ""}
<label class="field">Account<select name="account_id"><option value="">Choose an account</option>{options}</select></label>
{box("told_by", "Who told you")}{box("phone", "New phone")}
{box("billing_street", "New street")}{box("billing_city", "City")}{box("billing_state", "State")}{box("billing_zip", "Zip")}
<p class="mute">A new street needs its city, state and zip, because those always follow the address.</p>
<button class="go">Add to the list</button></form>
<h2>Six-month check-ins ({len(accounts)})</h2><div class="mute">Active customers, next one due first. Nothing is sent automatically.</div>
<div class="card"><p><b>When they join:</b> {rules.ONBOARDING_NOTE}</p><p><b>Every six months:</b> {rules.CHECK_IN_NOTE}</p></div>
<div class="card scroll"><table><tr><th>Account</th><th>Details we have</th><th>Ask again</th><th></th></tr>{"".join(rows)}</table></div>"""
