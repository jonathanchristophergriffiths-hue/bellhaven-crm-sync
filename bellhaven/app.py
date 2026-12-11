"""Local review app. Nothing reaches the CRM unless someone clicks Approve here.

    python -m bellhaven.app      then open http://127.0.0.1:8765
"""
import hmac
import secrets
import threading
from html import escape
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, quote, urlsplit

from . import config, contacts, executor, notes, run
from .crm import Crm, CrmError
from .scraper import ScrapeError
from .store import Store

PORT = 8765
FORM_KEY = secrets.token_hex(16)   # stops other websites from posting to this app
WRITE_LOCK = threading.Lock()      # one decision at a time, so a double click cannot write twice

KINDS = {  # kind: (heading, one-line explanation), in review order
    "contact_update": ("Customer updates", "New address or phone, reported by the customer."),
    "chow": ("Change of ownership", "Revenue and open AR: keep the old account, create a new one, link them."),
    "chow_link": ("Change of ownership, account already exists", "Link the old account to the current one."),
    "reparent": ("Wrong parent", "Listed by Bellhaven, filed under someone else in the CRM."),
    "duplicate": ("Duplicates", "Second account for the same building."),
    "rename": ("Outdated name", "Right account and parent, old name."),
    "fix_zip": ("Wrong zip", "Right account, zip does not match."),
    "fix_details": ("Wrong address or care type", "Right account, details do not match."),
    "create": ("Missing from the CRM", "On the website with no CRM account."),
    "review": ("Needs a person to check", "Not enough proof to change ownership."),
    "address": ("Your call", "Low confidence. The website alone cannot settle it."),
}
TABS = {"pending": "To review", "applied": "Approved", "rejected": "Rejected", "matches": "All locations", "contacts": "Contact details", "notes": "How it works"}

CSS = """
:root { --ink:#1d2730; --mute:#5d6b77; --line:#dce2e7; --bg:#f4f6f8; --go:#17694a; --no:#a33a2c; --blue:#20598c; }
* { box-sizing:border-box } body { margin:0; background:var(--bg); color:var(--ink); font:15px/1.5 "Segoe UI",system-ui,sans-serif }
header { background:#fff; border-bottom:1px solid var(--line); position:sticky; top:0; z-index:2 }
.in { max-width:1000px; margin:0 auto; padding:14px 20px } header .in { display:flex; gap:18px; align-items:center; flex-wrap:wrap }
h1 { font-size:18px; margin:0 } h2 { font-size:18px; margin:34px 0 2px } h3 { font-size:16px; margin:0 }
a { color:var(--blue) } .mute { color:var(--mute); font-size:13px } nav { display:flex; gap:4px; flex:1; flex-wrap:wrap }
nav a { padding:6px 12px; border-radius:6px; text-decoration:none; color:var(--ink) } nav a.on { background:#e3ebf2; font-weight:600 }
.card { background:#fff; border:1px solid var(--line); border-radius:8px; padding:18px; margin:12px 0; scroll-margin-top:80px }
.top { display:flex; justify-content:space-between; gap:12px; align-items:start }
.tag { font-size:12px; border-radius:4px; padding:2px 8px; background:#e8edf1; white-space:nowrap }
.High { background:#dcefe6; color:var(--go) } .Low { background:#f8e7d2; color:#80490a }
ul { margin:8px 0; padding-left:20px } table { border-collapse:collapse; width:100%; margin:8px 0; font-size:14px }
th,td { text-align:left; padding:5px 10px 5px 0; border-bottom:1px solid var(--line); vertical-align:top; overflow-wrap:anywhere }
th { color:var(--mute); font-weight:500; font-size:13px } .scroll { overflow-x:auto }
.change { background:#f2f7fb; border-left:3px solid var(--blue); padding:8px 14px; margin:12px 0 } .old { color:var(--mute); text-decoration:line-through }
.yes { color:var(--go) } .diff { color:var(--no); font-weight:600 } summary { cursor:pointer; margin-top:8px }
form { margin:0 } .act { display:flex; gap:8px; margin-top:12px; flex-wrap:wrap }
button { font:inherit; border:1px solid var(--line); background:#fff; border-radius:6px; padding:7px 16px; cursor:pointer }
button.go { background:var(--go); border-color:var(--go); color:#fff } button.no { color:var(--no); border-color:var(--no) }
button:disabled { opacity:.45; cursor:not-allowed } input { font:inherit; padding:7px 10px; border:1px solid var(--line); border-radius:6px; flex:1; min-width:180px }
.field { display:block; margin:10px 0; max-width:440px } .field input,.field select { display:block; width:100%; margin-top:3px }
select { font:inherit; padding:7px 10px; border:1px solid var(--line); border-radius:6px; background:#fff }
.wide { flex-basis:100%; font-size:14px } .wide input { min-width:0; flex:none }
.msg { padding:10px 14px; border-radius:6px; margin:14px 0; background:#dcefe6 } .err { background:#f9e1dd } .note { background:#fbf3dc }
"""


def crm_link(account_id, text=None):
    url = f"{config.BASE_URL}/crm/{config.TOKEN}/accounts/{quote(account_id)}"
    return f'<a href="{escape(url)}" target="_blank" rel="noreferrer">{escape(text or account_id)}</a>'


def render_change(op, names):
    rows = []
    for field, value in op["fields"].items():
        shown = {"$NEW_ID": "the new account's id"}.get(value, value)
        if value in names:
            shown = f"{names[value]} ({value})"
        old = op.get("before", {}).get(field)
        before = f'<span class="old">{escape(names.get(old, str(old)))}</span> → ' if old and old != value else ""
        rows.append(f"<tr><th>{escape(field)}</th><td>{before}{escape(str(shown))}</td></tr>")
    title = "Create a new account" if op["action"] == "create" else f"Update {crm_link(op['account_id'])}"
    return f'<div class="change"><b>{title}</b><div class="scroll"><table>{"".join(rows)}</table></div></div>'


def render_account(account):
    facts = (f"{crm_link(account['id'], account['name'])} · {escape(account['parent'])} · {escape(account['status'])} · "
             f"revenue ${account['revenue']:,.0f} · open AR ${account['ar']:,.0f}")
    if not account["evidence"]:
        return f"<p>{facts}</p>"
    rows = "".join(
        f"<tr><th>{escape(e['label'])}</th><td>{escape(e['site'])}</td><td>{escape(e['crm'])}</td>"
        f"<td class=\"{'yes' if e['ok'] else 'diff'}\">{'agrees' if e['ok'] else 'differs'}</td></tr>"
        for e in account["evidence"])
    return (f'<p>{facts}</p><div class="scroll"><table><tr><th></th><th>Website</th><th>CRM</th><th></th></tr>{rows}</table></div>')


def new_parent(proposal, names):
    """The parent a facility would sit under after this change, or "" if the parent stays."""
    for op in proposal["ops"]:
        if "parent_id" in op["fields"]:
            return names.get(op["fields"]["parent_id"], "the new parent").replace(" (Parent Account)", "")
    return ""


def render_card(row, names, by_id):
    p = row["body"]
    needs = by_id.get(p["depends_on"]) if p["depends_on"] else None
    blocked = needs is not None and needs["status"] != "applied"
    out = [f'<div class="card" id="{p["id"]}"><div class="top"><h3>{escape(p["title"])}</h3>'
           f'<span class="tag {p["confidence"]}">{p["confidence"]} confidence</span></div>',
           "<ul>" + "".join(f"<li>{escape(w)}</li>" for w in p["why"]) + "</ul>"]
    if p["advice"]:
        out.append(f'<div class="msg note">{escape(p["advice"])}</div>')
    out += [render_change(op, names) for op in p["ops"]]
    if p["accounts"]:
        out.append("<details open><summary>Evidence</summary>" + "".join(map(render_account, p["accounts"])) + "</details>")
    if p["source_url"]:
        out.append(f'<a href="{escape(p["source_url"])}" target="_blank" rel="noreferrer">Website page</a>')
    if row["message"]:
        out.append(f'<div class="msg {"err" if row["status"] == "failed" else ""}">{escape(row["message"])}</div>')
    if row["reason"]:
        out.append(f'<p>Reviewer note: {escape(row["reason"])}</p>')
    if row["status"] in ("pending", "failed"):
        if blocked:
            out.append(f'<div class="msg note">Approve "{escape(needs["body"]["title"])}" first. '
                       "This one points to that account.</div>")
        parent = new_parent(p, names)
        confirm = (f'<label class="wide"><input type="checkbox" name="confirmed" value="{escape(parent)}"> '
                   f"I checked that this belongs under {escape(parent)} (optional)</label>") if parent else ""
        out.append(f'<form class="act" method="post" action="/decide"><input type="hidden" name="key" value="{FORM_KEY}">'
                   f'<input type="hidden" name="id" value="{p["id"]}">'
                   f'<button class="go" name="do" value="approve" {"disabled" if blocked else ""}>Approve and write</button>'
                   '<input name="reason" aria-label="Purpose or reason" placeholder="Purpose or reason (optional)">'
                   '<button class="no" name="do" value="reject">Reject</button>' + confirm + "</form>")
    else:
        out.append(f'<p class="mute">Decided {escape(row["decided_at"])}</p>')
    return "".join(out) + "</div>"


def is_ready(row):
    return row["status"] == "pending" and bool(row["body"].get("ready"))


def render_ready(rows):
    """Updates where the account is clearly right, approved together with one click."""
    items = "".join(f'<li><a href="#{r["id"]}">{escape(r["body"]["title"])}</a></li>' for r in rows)
    ids = "".join(f'<input type="hidden" name="id" value="{r["id"]}">' for r in rows)
    return (f'<h2>Ready to update ({len(rows)})</h2><div class="mute">The parent and at least two of name, address and care '
            f'already match.</div><div class="card"><ul>{items}</ul><form method="post" action="/approve-ready">'
            f'<input type="hidden" name="key" value="{FORM_KEY}">{ids}'
            f'<button class="go">Approve all {len(rows)} and write</button></form></div>')


def render_page(store, tab, done_id, extra=""):
    rows, last = store.all(), store.last_run()
    by_id = {r["id"]: r for r in rows}
    groups = {"pending": [r for r in rows if r["status"] in ("pending", "failed")],
              "applied": [r for r in rows if r["status"] == "applied"],
              "rejected": [r for r in rows if r["status"] == "rejected"],
              "matches": last["matches"] if last else []}
    names = {a["id"]: a["name"] for r in rows for a in r["body"]["accounts"]}
    for r in rows:  # show the parent's name instead of a bare id
        for op in r["body"]["ops"]:
            if "parent_id" in op["fields"]:
                names.setdefault(op["fields"]["parent_id"], config.PARENT_NAME)
    tabs = "".join(f'<a href="/?tab={t}" class="{"on" if t == tab else ""}">{label}'
                   f'{f" ({len(groups[t])})" if t in groups else ""}</a>'
                   for t, label in TABS.items())
    body = []
    if done_id in by_id:
        r = by_id[done_id]
        ids = {op["account_id"] for op in r["body"]["ops"] if op["action"] == "update"} | {r["created_account"]}
        links = " · ".join(crm_link(i, f"Open {i} in the CRM") for i in sorted(ids) if i)
        words = {"applied": "Approved", "rejected": "Rejected", "failed": "Not written"}.get(r["status"], "Waiting for review")
        body.append(f'<div class="msg {"err" if r["status"] == "failed" else ""}"><b>{words}: {escape(r["body"]["title"])}</b>'
                    f'<br>{escape(r["message"] or "Nothing was written to the CRM.")}<br>{links}</div>')
    ready = [r for r in groups["pending"] if is_ready(r)]
    if tab in ("contacts", "notes"):
        body.append(extra)
    elif last:
        c = last["counts"]
        body.append(f'<p class="mute">Last run {escape(last["at"])}: {last["locations"]} communities on the website, '
                    f'{c["new"]} new proposals, {c["already_decided"]} already decided and skipped.</p>')
        body += [f'<div class="msg note">{escape(w)}</div>' for w in last["warnings"]]
    if tab == "pending" and ready:
        body.append(render_ready(ready))
    if tab == "matches":
        table = "".join(
            f'<tr><td><a href="{escape(m["url"])}" target="_blank" rel="noreferrer">{escape(m["location"])}</a></td>'
            f'<td>{crm_link(m["account_id"], m["account"]) if m["account_id"] else "none"}</td>'
            f'<td>{escape(m["result"])}</td><td>{escape(", ".join(m.get("differences", [])) or "none")}</td></tr>' for m in groups["matches"])
        body.append('<div class="card scroll"><table><tr><th>Website</th><th>CRM account at last run</th><th>Result</th><th>Parent, name, address or care that differs</th></tr>'
                    f"{table}</table></div>")
    elif tab in groups:
        for kind, (heading, about) in KINDS.items():
            found = [r for r in groups[tab] if r["body"]["kind"] == kind]
            if found:
                body.append(f'<h2>{heading} ({len(found)})</h2><div class="mute">{about}</div>')
                body += [render_card(r, names, by_id) for r in found]
        if not groups[tab]:
            body.append('<div class="card">Nothing here.</div>')
    return (f'<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width">'
            f"<title>Bellhaven CRM review</title><style>{CSS}</style><header><div class=\"in\"><h1>Bellhaven CRM review</h1>"
            f'<nav>{tabs}</nav><form method="post" action="/run"><input type="hidden" name="key" value="{FORM_KEY}">'
            f'<button>Run pipeline</button></form></div></header><main class="in">{"".join(body)}</main></html>')


def decide(store, crm, proposal_id, action, reason):
    row = store.get(proposal_id)
    if row is None or row["status"] not in ("pending", "failed"):
        return  # unknown or already decided
    if action == "reject":
        store.decide(proposal_id, "rejected", reason)
        return
    if action != "approve":
        return
    needs = row["body"]["depends_on"]
    if needs:
        first = store.get(needs)
        if first is not None and first["status"] != "applied":
            return
    try:
        message = executor.apply(crm, store, row["body"])
        store.decide(proposal_id, "applied", reason, message)
        if row["body"]["kind"] == "contact_update":
            store.confirm(row["body"]["ops"][0]["account_id"])
    except (executor.Refused, CrmError) as error:
        store.decide(proposal_id, "failed", reason, str(error))


class Handler(BaseHTTPRequestHandler):
    def _send(self, status, body="", location=None):
        data = body.encode()
        self.send_response(status)
        if location:
            self.send_header("Location", location)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        url = urlsplit(self.path)
        if url.path != "/":
            return self._send(404, "Not found")
        query = parse_qs(url.query)
        tab = query.get("tab", ["pending"])[0]
        store = Store(config.DB_PATH)
        try:
            extra = notes.page() if tab == "notes" else ""
            if tab == "contacts":
                extra = contacts.page(store, Crm(config.BASE_URL, config.TOKEN), FORM_KEY)
            self._send(200, render_page(store, tab if tab in TABS else "pending", query.get("done", [""])[0], extra))
        except CrmError as error:
            self._send(502, f"Could not read the CRM: {escape(str(error))}")
        finally:
            store.close()

    def do_POST(self):
        size = int(self.headers.get("Content-Length") or 0)
        fields = parse_qs(self.rfile.read(size).decode())
        form = {k: v[0] for k, v in fields.items()}
        if not hmac.compare_digest(form.get("key", "").encode(), FORM_KEY.encode()):
            return self._send(403, "This page is out of date. Go back and reload it.")
        with WRITE_LOCK:
            store, crm = Store(config.DB_PATH), Crm(config.BASE_URL, config.TOKEN)
            try:
                if self.path == "/decide":
                    note = form.get("reason", "").strip()
                    if form.get("confirmed"):
                        note = f"{note} [Reviewer checked the parent: {form['confirmed']}]".strip()
                    decide(store, crm, form.get("id", ""), form.get("do", ""), note)
                    return self._send(303, location=f"/?done={quote(form.get('id', ''))}")
                if self.path == "/approve-ready":
                    for proposal_id in fields.get("id", []):  # only what was on the screen when they clicked
                        row = store.get(proposal_id)
                        if row and is_ready(row):
                            decide(store, crm, proposal_id, "approve", "Approved with the ready group")
                    return self._send(303, location="/?tab=applied")
                if self.path == "/contact":
                    try:
                        proposal_id = contacts.submit(store, crm, form)
                    except contacts.Invalid as error:
                        page = contacts.page(store, crm, FORM_KEY, form, str(error))
                        return self._send(400, render_page(store, "contacts", "", page))
                    return self._send(303, location=f"/?done={proposal_id}")
                if self.path == "/confirm":
                    store.confirm(contacts.find(crm, form.get("account_id", ""))["account_id"])
                    return self._send(303, location="/?tab=contacts")
                if self.path == "/run":
                    run.run(store, crm, config.BASE_URL)
                    return self._send(303, location="/")
                return self._send(404, "Not found")
            except (ScrapeError, CrmError, ValueError) as error:
                return self._send(502, f"Run stopped, nothing queued: {escape(str(error))}")
            finally:
                store.close()

    def log_message(self, *args):
        pass


def main():
    config.require()
    print(f"Review app: http://127.0.0.1:{PORT}  (Ctrl+C to stop)")
    ThreadingHTTPServer(("127.0.0.1", PORT), Handler).serve_forever()


if __name__ == "__main__":
    main()
