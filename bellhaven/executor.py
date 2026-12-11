"""Write one approved proposal to the CRM. This is the only module that writes."""
from . import normalize as norm
from . import rules
from .matcher import WATCHED, billing_locked


class Refused(RuntimeError):
    """The write was stopped because it is no longer safe."""


def _same(a, b):
    return (a or "") == (b or "")


def _verify(crm, account_id, fields):
    saved = crm.get(account_id)
    wrong = [f for f, value in fields.items() if not _same(saved.get(f), value)]
    if wrong:
        raise Refused(f"The CRM accepted the write to {account_id} but did not save: {', '.join(wrong)}.")


def _create(crm, store, proposal, fields):
    row = store.get(proposal["id"])
    account_id = row["created_account"]
    if not account_id:
        # A lost response to an earlier try could have left the account behind. Reuse it.
        existing = [a for a in crm.accounts()
                    if a["parent_id"] == fields["parent_id"] and a["billing_state"] == fields["billing_state"]
                    and norm.zip5(a["billing_zip"]) == fields["billing_zip"]
                    and norm.street(a["billing_street"]) == norm.street(fields["billing_street"])]
        account_id = (existing[0] if existing else crm.create(fields))["account_id"]
        store.remember_created(proposal["id"], account_id)
    _verify(crm, account_id, {k: v for k, v in fields.items() if k != "note"})
    return account_id


def _update(crm, op, fields):
    current = crm.get(op["account_id"])
    if all(_same(current.get(f), v) for f, v in fields.items()):
        return  # already written by an earlier try
    changed = [f for f in WATCHED if not _same(current.get(f), op["expect"].get(f))]
    if changed:
        raise Refused(f"{op['account_id']} changed in the CRM since this was proposed "
                      f"({', '.join(changed)}). Run the pipeline again.")
    # Last line of defense for the billing SOP, whatever the proposal says.
    if "parent_id" in fields and billing_locked(current):
        raise Refused("Billing SOP: this account has revenue and open AR, so its parent cannot change.")
    if rules.broken(fields):
        raise Refused(rules.broken(fields))
    crm.update(op["account_id"], fields)
    _verify(crm, op["account_id"], fields)
    # Nothing else may move. This is how a change of ownership leaves the old account as it was.
    after = crm.get(op["account_id"])
    touched = [f for f in current if f not in fields and f not in ("updated_at", "parent_name")
               and not _same(current[f], after.get(f))]
    if touched:
        raise Refused(f"The CRM also changed {', '.join(touched)} on {op['account_id']}. Check it by hand.")


def _check(crm, op):
    """Check the old account before creating its replacement."""
    current = crm.get(op["account_id"])
    changed = [f for f in WATCHED if f not in op["fields"] and not _same(current.get(f), op["expect"].get(f))]
    if changed:
        raise Refused(f"{op['account_id']} changed in the CRM since this was proposed "
                      f"({', '.join(changed)}). Run the pipeline again.")


def apply(crm, store, proposal):
    """Run every step. Returns a short message. Safe to call again after a failure."""
    new_id, done = None, []
    for op in proposal["ops"]:
        if op["action"] == "update":
            _check(crm, op)
    for op in proposal["ops"]:
        if op["action"] == "create":
            new_id = _create(crm, store, proposal, op["fields"])
            done.append(f"created {new_id}")
        else:
            fields = {k: new_id if v == "$NEW_ID" else v for k, v in op["fields"].items()}
            _update(crm, op, fields)
            done.append(f"updated {op['account_id']}")
    return "Saved and checked in the CRM: " + ", ".join(done) + "."
