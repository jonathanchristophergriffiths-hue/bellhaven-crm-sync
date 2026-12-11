"""Turn names, addresses and phones into comparable forms."""
import re

ADDRESS_WORDS = {
    "street": "st", "avenue": "ave", "road": "rd", "drive": "dr", "lane": "ln",
    "boulevard": "blvd", "court": "ct", "place": "pl", "parkway": "pkwy",
    "highway": "hwy", "pk": "pike",
    "north": "n", "south": "s", "east": "e", "west": "w",
    "northwest": "nw", "northeast": "ne", "southwest": "sw", "southeast": "se",
}
NAME_WORDS = {"rehabilitation": "rehab", "centre": "center"}
NAME_FILLER = {"the", "of", "at", "and"}

# Website wording -> CRM care_type wording.
CARE_TYPES = {
    "Assisted Living": "Assisted Living",
    "Memory Support": "Memory Care",
    "Short-Term Rehabilitation & Nursing": "Skilled Nursing",
}


def _words(text):
    return re.sub(r"[^a-z0-9 ]+", " ", (text or "").lower().replace("'", "")).split()


def street(text):
    return " ".join(ADDRESS_WORDS.get(w, w) for w in _words(text))


def name(text):
    joined = " ".join(NAME_WORDS.get(w, w) for w in _words(text)).replace("health care", "healthcare")
    return " ".join(w for w in joined.split() if w not in NAME_FILLER)


def phone(text):
    return re.sub(r"\D", "", text or "")[-10:]


def zip5(text):
    return (text or "").strip()[:5]


def is_po_box(text):
    return bool(re.match(r"\s*p\.?\s*o\.?\s*box\b", text or "", re.I))


def care(labels):
    """Website or CRM care labels, in CRM wording."""
    return [CARE_TYPES.get(label, label) for label in labels if label]


def parent(text):
    return (text or "").replace("(Parent Account)", "").strip().lower()


def differences(location, account):
    """The parent and its three child variables, normalized first and then compared.

    Returns what still differs. An empty list is a clean match.
    """
    address = lambda street_, city, state, zip_: (street(street_), place(city, state), zip5(zip_))
    agrees = {
        "parent": parent(location["parent"]) == parent(account["parent_name"]),
        "name": name(location["name"]) == name(account["name"]),
        "address": address(location["street"], location["city"], location["state"], location["zip"]) == address(
            account["billing_street"], account["billing_city"], account["billing_state"], account["billing_zip"]),
        "care": account["care_type"] in care(location["care"]),
    }
    return [field for field, ok in agrees.items() if not ok]


def place(city, state):
    return ((city or "").strip().lower(), (state or "").strip().upper())
