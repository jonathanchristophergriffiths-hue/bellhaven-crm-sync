"""The How it works tab: the logic in plain words, kept beside the code that does it."""
from . import rules

SECTIONS = [
    ("What it does", [
        "Reads every community on the Bellhaven website.",
        "Finds the matching account in the CRM.",
        "Queues each difference here. Nothing reaches the CRM until someone approves it.",
    ]),
    ("How a match is made", [
        "Formatting is cleaned up first, so \"Northwest\" equals \"NW\" and \"Memory Support\" equals \"Memory Care\".",
        "Then four things are compared: the parent, and the child's name, address and care.",
        "The same building is a match. So is the same name in the same city.",
        "The same name in another city is not a match. Amberly Manor in Colorado is not the one in Ohio.",
    ]),
    ("Ready to update", [
        "The parent matches, and at least two of name, address and care match too.",
        "These can all be approved with one click, because the account is clearly the right one.",
        "Anything that moves, creates, closes or links an account is reviewed on its own.",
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
    ]),
    ("Safe to run every day", [
        "A decision is remembered, so the same change is never proposed twice.",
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
