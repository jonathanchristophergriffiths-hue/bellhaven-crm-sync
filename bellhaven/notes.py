"""The How it works tab: the logic in plain words, kept beside the code that does it."""
from . import ownership, rules, systems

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
        "Under Bellhaven, not on the website: sold if another owner has an account there, otherwise Needs Review.",
    ]),
    ("SOP: the website and CRM name different parents", [
        "The app looks for a second detail besides the address: name, phone or administrator.",
        "One or more agree: the owner is supported. Only the address agrees: check the owner first.",
        *ownership.OWNER_STEPS,
    ]),
    ("SOP: not on the website and no known owner", ownership.ARCHIVE_STEPS),
    ("Veracity percent", [
        "Each variable gets a percent for how likely its value is to be true.",
        "The more the website and the CRM agree, the higher every percent goes.",
        "The parent counts most (40), then address (25), name (20), care (10) and phone (5).",
        "A value only one system has starts at 50%. A value typed in by hand gets 90%.",
        "An item's percent is its weakest value that would be written. The lowest are at the top.",
        "These are scores from rules, used to decide what to look at first. They are not measured odds.",
    ]),
    ("Sync to CRM", [
        "The big button writes everything shown, then checks the website again. Sync this one writes a single item.",
        "Sort by percent, or show only the items where the parent and at least two of name, address and care match.",
        "Click Edit to fix a value first. Click Leave out for anything that should not be written.",
        "The parent cannot be typed over, because the billing rule decides it.",
    ]),
    ("Connected systems", [
        systems.RULE,
        "After each sync, the new CRM values are passed on and every log runs again.",
        "Billing, marketing and support are modeled, because the sandbox does not include them.",
    ]),
    ("Billing rule", [
        "Revenue history and open AR above zero: the parent never changes. The old account stays as it is, "
        "a new one is created under the correct parent, and the old one links to it.",
        "No revenue history, or no open AR: the existing account moves directly.",
        "If the new owner already has an account at that address, the old one links to it. Sandusky is the example.",
    ]),
    ("Duplicates and missing facilities", [
        "Two accounts for one building: the better one stays, and the other is marked Inactive and points to it.",
        "Under Bellhaven but not on the website, with no known new owner: marked Needs Review, and the parent stays.",
        "If a customer left, archiving is recommended, so we can pull up their name if they come back.",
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
