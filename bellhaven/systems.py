"""The Systems tab: where the data goes after the website, and a log for each stop.

The website, this app and the CRM are checked for real. The sandbox has no downstream
tools, so those three are modeled here: each keeps its own copy of the fields it needs,
and its log compares that copy with the CRM.
"""
from html import escape

from . import scraper, sync
from .crm import CrmError

RULE = "If a system's copy of an account differs from the CRM, it is out of sync, and its log names the account and the field."

REAL = {"website": ("Website", "Where the facts come from"), "app": ("This app", "Finds and fixes differences"),
        "crm": ("CRM", "Salesforce, or this sandbox")}
DOWNSTREAM = {  # system: (name, likely tool, the CRM fields it needs)
    "billing": ("Billing / ERP", "Tool not known",
                ["name", "parent_id", "billing_street", "billing_city", "billing_state", "billing_zip", "outstanding_ar"]),
    "marketing": ("Marketing automation", "Tool not known", ["name", "parent_id", "care_type", "status"]),
    "support": ("Support desk", "Zendesk", ["name", "phone", "billing_street", "billing_city", "billing_state",
                                            "billing_zip", "status"]),
}


def copy_to(store, system, accounts):
    """Send the CRM's current values to one modeled system."""
    fields = DOWNSTREAM[system][2]
    store.save_copy(system, {a["account_id"]: {f: a.get(f) for f in fields} for a in accounts})


def copy_to_all(store, accounts, only_missing=False):
    for system in DOWNSTREAM:
        if not (only_missing and store.load_copy(system)):
            copy_to(store, system, accounts)


def compare_copy(store, system, accounts):
    """Problems in one modeled system: accounts it lacks and values that differ."""
    copy, problems = store.load_copy(system), []
    for a in accounts:
        mine = copy.get(a["account_id"])
        if mine is None:
            problems.append(f"{a['name']} ({a['account_id']}) is in the CRM but has not arrived here.")
            continue
        problems += [f"{a['name']} ({a['account_id']}): {field} is \"{value or ''}\" here and \"{a.get(field) or ''}\" in the CRM."
                     for field, value in mine.items() if (value or "") != (a.get(field) or "")]
    return problems


def check_crm(store, accounts):
    """Is everything this app wrote still in the CRM?"""
    live, written = {a["account_id"]: a for a in accounts}, {}
    for row in sorted((r for r in store.all() if r["status"] == "applied"), key=lambda r: r["decided_at"]):
        for op in sync.with_edits(row)["ops"]:
            account_id = op.get("account_id") or row["created_account"]
            for field, value in op["fields"].items():
                if field != "note":
                    written[account_id, field] = row["created_account"] if value == "$NEW_ID" else value
    problems = []
    for (account_id, field), value in written.items():
        now = live.get(account_id)
        if now is None:
            problems.append(f"{account_id} was written but is no longer in the CRM.")
        elif (now.get(field) or "") != (value or ""):
            problems.append(f"{now['name']} ({account_id}): {field} was written as \"{value}\" but is now \"{now.get(field) or ''}\".")
    return problems, f"{len(accounts)} accounts read. {len(written)} written values checked."


def run_log(store, crm, base_url, system, scrape=scraper.scrape):
    """Check one system and save its log."""
    problems, summary = [], ""
    try:
        if system == "website":
            locations, warnings = scrape(base_url)
            summary = " ".join([f"{len(locations)} communities read."] + warnings)
        elif system == "app":
            rows = store.all()
            problems = [f"{r['body']['title']}: {r['message']}" for r in rows if r["status"] == "failed"]
            waiting = sum(r["status"] == "pending" for r in rows)
            summary = f"{waiting} waiting for Sync to CRM."
        elif system == "crm":
            problems, summary = check_crm(store, crm.accounts())
        else:
            accounts = crm.accounts()
            if not store.load_copy(system):
                copy_to(store, system, accounts)
            problems = compare_copy(store, system, accounts)
            summary = f"{len(accounts)} accounts compared with the CRM."
    except (scraper.ScrapeError, CrmError, ValueError) as error:
        problems = [f"Could not be checked: {error}"]
    store.save_log(system, {"problems": problems, "summary": summary})


def _box(system, name, tool, modeled, log, key):
    status = ('<span class="mute">Not checked yet</span>' if log is None else
              '<b class="good">In sync</b>' if not log["problems"] else
              f'<b class="low">{len(log["problems"])} problem{"s" if len(log["problems"]) > 1 else ""}</b>')
    kind = "Modeled" if modeled else "Live check"
    return (f'<div class="sys{" modeled" if modeled else ""}"><b>{name}</b><div class="mute">{tool}</div>'
            f'<div><span class="tag">{kind}</span></div><div>{status}</div>'
            f'<form method="post" action="/log">{key}<button name="system" value="{system}">Run log</button></form></div>')


def page(store, form_key):
    key = f'<input type="hidden" name="key" value="{form_key}">'
    logs = store.load_logs()
    arrow = '<div class="arrow" aria-hidden="true">→</div>'
    chain = arrow.join(_box(s, *REAL[s], False, logs.get(s), key) for s in REAL)
    down = "".join(_box(s, name, tool, True, logs.get(s), key) for s, (name, tool, _) in DOWNSTREAM.items())
    out = [f'<h2>Connected systems</h2><p>{RULE}</p><div class="card"><div class="flow">{chain}{arrow}'
           f'<div class="down">{down}</div></div>'
           f'<form class="act" method="post" action="/log">{key}<button name="system" value="all">Run every log</button></form></div>',
           '<p class="mute">The website, this app and the CRM are checked for real. The three tools after the CRM are a model, '
           "because the sandbox does not have them. Salesforce and Zendesk come from Clipboard Health's public job posts. "
           "Their billing and marketing tools are not known.</p>"]
    for system in [*REAL, *DOWNSTREAM]:
        log = logs.get(system)
        if not log:
            continue
        name = (REAL.get(system) or DOWNSTREAM[system])[0]
        lines = "".join(f"<li>{escape(p)}</li>" for p in log["problems"]) or "<li>No problems found.</li>"
        resend = (f'<form method="post" action="/resend">{key}<button name="system" value="{system}">Send CRM values again</button></form>'
                  if system in DOWNSTREAM and log["problems"] else "")
        out.append(f'<div class="card"><div class="top"><h3>{name} log</h3><span class="mute">{escape(log["at"])}</span></div>'
                   f'<p>{escape(log["summary"])}</p><ul>{lines}</ul>{resend}</div>')
    return "".join(out)
