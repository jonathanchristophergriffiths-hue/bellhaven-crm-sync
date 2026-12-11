"""The Systems tab: each stage the data goes through, and an error check for each one.

The first three stages are checked for real. The sandbox has no downstream tools, so
billing, marketing and support are modeled: each keeps its own copy of the fields it
needs, and its log compares that copy with the CRM.
"""
from html import escape

from . import matcher, scraper, sync
from .crm import CrmError

RULE = "If a system's copy of an account differs from the CRM, it is out of sync, and its log names the account and the field."

STAGES = {  # stage: (name, what syncs, what its log checks)
    "scraper": ("1. Scraper", "Name, address, care, phone, administrator",
                "Page errors, missing page sections, change in the number of communities"),
    "engine": ("2. Veracity and billing rule", "Percent for each field, and the change of ownership rule",
               "Unreadable revenue or AR, tie-breaks"),
    "crm": ("3. Sync to CRM (Salesforce)", "New and updated accounts, change of ownership links",
            "Refused writes and API errors, then reads every written value back"),
    "billing": ("4. Billing / ERP", "Parent, address, open AR, change of ownership link",
                "Accounts still waiting to arrive, values that differ, open AR with no owner"),
    "marketing": ("Marketing automation", "Name, parent, care type, status", "Accounts still waiting to arrive, values that differ"),
    "support": ("Support desk (Zendesk)", "Name, phone, address, status", "Accounts still waiting to arrive, values that differ"),
}
ADDRESS = ["billing_street", "billing_city", "billing_state", "billing_zip"]
DOWNSTREAM = {  # modeled stage: the CRM fields it holds
    "billing": ["name", "parent_id", "status", "outstanding_ar", "chow_current_account", *ADDRESS],
    "marketing": ["name", "parent_id", "care_type", "status"],
    "support": ["name", "phone", "status", *ADDRESS],
}


def copy_to(store, system, accounts):
    """Send the CRM's current values to one modeled system."""
    fields = DOWNSTREAM[system]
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


def check_scraper(store, base_url, scrape):
    locations, warnings = scrape(base_url)  # raises on a page error or a missing section
    last, problems = store.last_run(), []
    if last and last["locations"] != len(locations):
        problems.append(f"The website now has {len(locations)} communities. The last run had {last['locations']}.")
    return problems, f"{len(locations)} communities read. Every page loaded with a name, address and care.", warnings


def check_engine(store, accounts):
    problems, locked = [], 0
    for a in accounts:
        try:
            locked += matcher.billing_locked(a)
        except ValueError:
            problems.append(f"{a['name']} ({a['account_id']}): revenue \"{a['lifetime_revenue']}\" or open AR "
                            f"\"{a['outstanding_ar']}\" cannot be read.")
    ties = [f"Tie-break: {r['body']['title']}. The duplicates were equally good, so check this pick." for r in store.all()
            if r["status"] == "pending" and any("tie-break" in w for w in r["body"]["why"])]
    return problems, (f"Revenue and open AR read on {len(accounts)} accounts. "
                      f"{locked} have both, so their parent is protected."), ties


def check_sync(store, accounts):
    refused = [f"{r['body']['title']}: {r['message']}" for r in store.all() if r["status"] == "failed"]
    changed, summary = check_crm(store, accounts)
    return refused + changed, summary, []


def check_downstream(store, system, accounts):
    if not store.load_copy(system):
        copy_to(store, system, accounts)
    problems, notes = compare_copy(store, system, accounts), []
    if system == "billing":
        ids = {a["account_id"] for a in accounts}
        for a in accounts:
            if matcher.money(a, "outstanding_ar") <= 0:
                continue
            owed = f"{a['name']} ({a['account_id']}) has ${matcher.money(a, 'outstanding_ar'):,.0f} open AR"
            if a["parent_id"] not in ids:
                problems.append(f"{owed} but no parent account.")
            elif a["duplicate_of_account"]:
                problems.append(f"{owed} but is marked as a duplicate.")
            elif a["status"] == "Inactive":
                notes.append(f"{owed} but is Inactive. Worth a look by billing.")
    return problems, f"{len(accounts)} accounts compared with the CRM.", notes


def run_log(store, crm, base_url, system, scrape=scraper.scrape):
    """Check one stage and save its log. Problems need fixing. Notes are worth knowing."""
    try:
        if system == "scraper":
            problems, summary, notes = check_scraper(store, base_url, scrape)
        elif system == "engine":
            problems, summary, notes = check_engine(store, crm.accounts())
        elif system == "crm":
            problems, summary, notes = check_sync(store, crm.accounts())
        else:
            problems, summary, notes = check_downstream(store, system, crm.accounts())
    except (scraper.ScrapeError, CrmError, ValueError) as error:
        problems, summary, notes = [f"Could not be checked: {error}"], "", []
    store.save_log(system, {"problems": problems, "summary": summary, "notes": notes})


def _box(system, log, key):
    modeled = system in DOWNSTREAM
    status = ('<span class="mute">Not checked yet</span>' if log is None else
              '<b class="good">In sync</b>' if not log["problems"] else
              f'<b class="low">{len(log["problems"])} problem{"s" if len(log["problems"]) > 1 else ""}</b>')
    return (f'<div class="sys{" modeled" if modeled else ""}"><b>{STAGES[system][0]}</b>'
            f'<div><span class="tag">{"Modeled" if modeled else "Live check"}</span></div><div>{status}</div>'
            f'<form method="post" action="/log">{key}<button name="system" value="{system}">Run log</button></form></div>')


def page(store, form_key):
    key = f'<input type="hidden" name="key" value="{form_key}">'
    logs = store.load_logs()
    arrow = '<div class="arrow" aria-hidden="true">→</div>'
    chain = arrow.join(_box(s, logs.get(s), key) for s in STAGES if s not in DOWNSTREAM)
    down = "".join(_box(s, logs.get(s), key) for s in DOWNSTREAM)
    table = "".join(f"<tr><td>{name}</td><td>{what}</td><td>{check}</td></tr>" for name, what, check in STAGES.values())
    out = [f'<h2>Connected systems</h2><p>{RULE}</p><div class="card"><div class="flow">{chain}{arrow}'
           f'<div class="down">{down}</div></div>'
           f'<form class="act" method="post" action="/log">{key}<button name="system" value="all">Run every log</button></form></div>',
           f'<div class="card scroll"><table><tr><th>Stage</th><th>What syncs</th><th>What its log checks</th></tr>{table}</table></div>',
           '<p class="mute">Stages 1 to 3 are checked for real. The tools after the CRM are a model, because the sandbox does '
           "not have them. Salesforce and Zendesk come from Clipboard Health's public job posts. "
           "Their billing and marketing tools are not known.</p>"]
    for system, (name, _, _) in STAGES.items():
        log = logs.get(system)
        if not log:
            continue
        lines = "".join(f'<li class="diff">{escape(p)}</li>' for p in log["problems"]) or "<li>No problems found.</li>"
        lines += "".join(f"<li>Note: {escape(n)}</li>" for n in log.get("notes", []))
        resend = (f'<form method="post" action="/resend">{key}<button name="system" value="{system}">Send CRM values again</button></form>'
                  if system in DOWNSTREAM and log["problems"] else "")
        out.append(f'<div class="card"><div class="top"><h3>{name}: log</h3><span class="mute">{escape(log["at"])}</span></div>'
                   f'<p>{escape(log["summary"])}</p><ul>{lines}</ul>{resend}</div>')
    return "".join(out)
