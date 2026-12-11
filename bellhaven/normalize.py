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


def place(city, state):
    return ((city or "").strip().lower(), (state or "").strip().upper())
