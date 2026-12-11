"""The How it works tab: the logic in plain words, kept beside the code that does it."""
from . import ownership, rules

SECTIONS = [
    ("What it does", [
        "Reads every community on the Bellhaven website.",
        "Finds the matching account in the CRM.",
        "Lists each difference here. Nothing reaches the CRM until someone clicks Sync to CRM.",
    ]),
    ("How a match is made", [
        "Formatting is cleaned up first, so \"Northwest\" equals \"NW\" and \"Memory Support\" equals \"Memory Care\".",
        "Then four things are compared: the parent, and the child's name, address and care.",
        "The same building is a match. So is the same name in the same city.",
        "The same name in another city is not a match. Amberly Manor in Colorado is not the one in Ohio.",
    ]),
    ("What each location is called", [
        "Confident match: everything agrees, so nothing changes.",
        "Match, needs a fix: the right account, but the parent, name, address, zip or care is wrong, or it has duplicates.",
        "No CRM account: the location is on the website only, so one is created.",
        "Under Bellhaven, not on the website: sold if another owner has an account there, Needs Review. Archive it if the customer left.",
    ]),
    ("SOP: not a current client, or the contact no longer works there", ownership.GONE_STEPS),
    ("SOP: current client, and the website and CRM name different parents", [
        "The app looks for a second detail besides the address: name, phone or administrator.",
        "One or more agree: the owner is checked. Only the address agrees: check the owner first if they are a current client, "
        "otherwise it goes on the monthly recheck list.",
        *ownership.OWNER_STEPS,
    ]),
    ("SOP: current client, not on the website and no known owner", ownership.ARCHIVE_STEPS),
    ("Veracity percent", [
        "Each item gets one percent, rounded to the nearest 10. The parent counts most (40), then address (25), name (20), care (10) and phone (5).",
        "Data that is on the website but not in the CRM yet is still good data, so it scores high.",
        "Owner not found is 30. A PO box against a street address is 50. An owner backed only by the address is 60.",
        "Nothing goes above 90. These are scores from rules, not measured odds.",
    ]),
    ("Sync to CRM", [
        "The big button writes everything shown, then checks the website again. Sync this one writes a single item.",
        "Sort by percent, or show only the items where the parent and at least two of name, address and care match.",
        "Click Edit to fix a value first. Click Leave out for anything that should not be written.",
        "The parent cannot be typed over, because the billing rule decides it.",
    ]),
    ("Newest record wins", [
        "Rule from my review: if a value that can change, such as the phone, is newer in the CRM, keep it. "
        "Otherwise update the CRM to the newest confirmed record, so both match.",
        "The website's date is when the daily check first saw that value. The CRM's is the account's last update.",
        "Website newer: the card shows the change and both dates. CRM newer: nothing is written, "
        "and a note at the top says the website is out of date.",
        "No dates to compare: the website is used, and the card says so.",
    ]),
    ("Billing rule", [
        "Revenue history and open AR above zero: the parent never changes. The old account stays as it is, "
        "a new one is created under the correct parent, and the old one links to it.",
        "No revenue history, or no open AR: the existing account moves directly.",
        "If the new owner already has an account at that address, the old one links to it. Sandusky is the example.",
    ]),
    ("Customers who moved or left", [
        "Moved: the name and at least two past details still match, so the same account is updated.",
        "If they are a current client, the app says to call first and ask if their address or phone changed.",
        "Current client means active, with revenue or open AR.",
    ]),
    ("Duplicates", [
        "Two accounts for one building: the better one stays, and the other is marked Inactive and points to it.",
    ]),
    ("Safe to run every day", [
        "Synced and left out items are remembered, so the same change never comes back.",
        "The account is read again before each write. If it changed, the write stops.",
        "It is read once more after the write, to confirm it saved and nothing else changed.",
    ]),
]


def page():
    cards = "".join(f'<h2>{title}</h2><div class="card"><ul>{"".join(f"<li>{line}</li>" for line in lines)}</ul></div>'
                    for title, lines in SECTIONS)
    fields = "".join(
        f"<tr><td>{label}</td><td>{rules.MEANING[behavior]}</td><td>{rules.FIELDS.get(base, (base,))[0] or '-'}</td></tr>"
        for label, behavior, base in rules.FIELDS.values())
    return (f'{cards}<h2>How each field behaves</h2><div class="card scroll"><table><tr><th>Field</th><th>Rule</th>'
            f"<th>Depends on</th></tr>{fields}</table></div>")


WHY = [
    ("Customer journey", "customer-journey.png",
     "From my side project, Contextual Content Engine. Each stage of the journey gets a trigger, a channel and a next step. "
     "If the CRM has the wrong parent or an old name, the wrong message reaches the wrong account."),
    ("GTM gap map", "gtm-gap-map.png",
     "Also from Contextual Content Engine, on demo data. It sorts what buyers hesitate on by stage and role. "
     "It uses the same idea as this app: compare two sources and act where they disagree."),
]


def why_page():
    return "".join(f'<h2>{title}</h2><div class="card why"><p>{caption}</p><img src="/img/{name}" alt="{title}"></div>'
                   for title, name, caption in WHY)
