"""Sync to CRM: write everything on the list that was not left out."""
import copy

from . import executor, rules, veracity
from .crm import CrmError

# Items that only link or close an account have no values to type over.
EDITABLE = {"create", "chow", "reparent", "rename", "fix_zip", "fix_details", "address", "contact_update", "review"}
VALUES = ["name", "billing_street", "billing_city", "billing_state", "billing_zip", "care_type", "phone"]
ARCHIVE = {"Needs Review": "Needs Review", "Inactive": "Archive (Inactive)"}  # the CRM has no separate archive status


def _target(proposal):
    """The step that typed values belong to: the new account if there is one, so a
    preserved old account is never edited."""
    return next((op for op in proposal["ops"] if op["action"] == "create"), proposal["ops"][0])


def planned(proposal):
    """What each editable field will be after the sync."""
    op = _target(proposal)
    fields = VALUES + (["status"] if proposal["kind"] == "review" else [])
    return {f: str(op["fields"].get(f, op.get("expect", {}).get(f)) or "") for f in fields}


def check_edits(proposal, form):
    """Return only the values that were really changed by hand."""
    if proposal["kind"] not in EDITABLE:
        raise ValueError("This item has no values to edit.")
    now = planned(proposal)
    typed = rules.clean({f: form[f] for f in VALUES if f in form})
    if "status" in now and "status" in form:
        if form["status"] not in ARCHIVE:
            raise ValueError("Status should be Needs Review or Archive.")
        if form["status"] == "Inactive" and float(_target(proposal)["expect"].get("outstanding_ar") or 0) > 0:
            raise ValueError("This account has open AR, so billing has to settle it before it is archived.")
        typed["status"] = form["status"]
    return {f: v for f, v in typed.items() if v != now[f]}


def with_edits(row):
    """The proposal with typed values put in and its percent worked out."""
    proposal = copy.deepcopy(row["body"])
    edits = row["edits"]
    if edits:
        final = {**planned(proposal), **edits}
        op = _target(proposal)
        op["fields"].update(edits)
        if "billing_street" in op["fields"]:  # city, state and zip always travel with the street
            op["fields"].update({f: final[f] for f in rules.tied_to("billing_street")})
        if op["action"] == "update":
            op["before"] = {f: op["expect"].get(f) for f in op["fields"] if f != "note"}
        for variable, fields in veracity.FIELDS.items():
            if set(fields) & set(edits):
                proposal["credits"][variable] = veracity.FROM_WEBSITE
                if variable not in proposal["at_stake"]:
                    proposal["at_stake"].append(variable)
    proposal["score"] = veracity.percent(proposal["credits"], proposal["cap"])
    return proposal


def sync(store, crm, ids):
    """Write these items. An item that points to another one goes after it.
    One failure does not stop the rest."""
    waiting = list(dict.fromkeys(ids))
    while waiting:
        later = []
        for proposal_id in waiting:
            row = store.get(proposal_id)
            if row is None or row["status"] not in ("pending", "failed"):
                continue  # unknown, left out, or already written
            needs = store.get(row["body"]["depends_on"]) if row["body"]["depends_on"] else None
            if needs and needs["status"] != "applied":
                later.append(proposal_id)
                continue
            try:
                message = executor.apply(crm, store, with_edits(row))
                store.decide(proposal_id, "applied", "", message)
                if row["body"]["kind"] == "contact_update":
                    store.confirm(row["body"]["ops"][0]["account_id"])
            except (executor.Refused, CrmError) as error:
                store.decide(proposal_id, "failed", "", str(error))
        if len(later) == len(waiting):
            for proposal_id in later:
                store.decide(proposal_id, "failed", "", "Not written. It points to another item, so sync that one first or both together.")
            return
        waiting = later
