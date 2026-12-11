"""One record that holds a parent and its child together: the same shape for both systems.

    Relationship(parent, name, address, care)

The parent plus the three child variables (name, address, care) always travel as one
value, so they cannot be mixed up between facilities. Every part of the system compares
the website with the CRM through `differences`, never field by field on its own.
"""
from collections import defaultdict
from dataclasses import dataclass

from . import normalize as norm

PARENT_SUFFIX = " (Parent Account)"
CHILD_VARIABLES = ("name", "address", "care")
FIELDS = ("parent", *CHILD_VARIABLES)


class IncompleteRelationship(ValueError):
    """A parent or child variable is missing, so the record cannot be trusted."""


@dataclass(frozen=True)
class Relationship:
    parent: str      # "Bellhaven Senior Living", without the CRM's "(Parent Account)" suffix
    name: str
    address: tuple   # (street, city, state, zip)
    care: tuple      # CRM wording. The website can list several, the CRM holds one.

    @property
    def missing(self):
        """Names of the fields that are empty."""
        out = [f for f in ("parent", "name") if not getattr(self, f)]
        if not all(self.address):
            out.append("address")
        if not self.care or not all(self.care):
            out.append("care")
        return out

    def require_complete(self):
        if self.missing:
            raise IncompleteRelationship(f"{self.name or 'Unnamed facility'} is missing: {', '.join(self.missing)}.")
        return self

    @property
    def building(self):
        """Comparable address. Two children under one parent must never share it."""
        street, city, state, zipcode = self.address
        return (norm.street(street), *norm.place(city, state), norm.zip5(zipcode))

    def as_dict(self):
        street, city, state, zipcode = self.address
        return {"parent": self.parent, "name": self.name,
                "address": f"{street}, {city}, {state} {zipcode}", "care": ", ".join(self.care)}


def parent_label(text):
    return (text or "").removesuffix(PARENT_SUFFIX).strip()


def from_location(location):
    """Website side. `location` is one dict from scraper.scrape."""
    return Relationship(
        parent_label(location["parent"]), location["name"],
        (location["street"], location["city"], location["state"], location["zip"]),
        tuple(norm.CARE_TYPES.get(c, c) for c in location["care"]))


def from_account(account, parents):
    """CRM side. `parents` maps account_id -> name, so the parent is read through
    parent_id (the real link) and not from the parent_name text beside it."""
    care = account.get("care_type") or ""
    return Relationship(
        parent_label(parents.get(account.get("parent_id") or "", "")), account.get("name") or "",
        tuple(account.get(f"billing_{f}") or "" for f in ("street", "city", "state", "zip")),
        (care,) if care else ())


def parent_names(accounts):
    return {a["account_id"]: a["name"] for a in accounts if not a.get("parent_id")}


def differences(site, crm):
    """Which of parent, name, address and care disagree. An empty list means verified."""
    agrees = {
        "parent": bool(site.parent) and site.parent.lower() == crm.parent.lower(),
        "name": bool(site.name) and norm.name(site.name) == norm.name(crm.name),
        "address": all(site.address) and site.building == crm.building,
        "care": bool(crm.care) and set(crm.care) <= set(site.care),
    }
    return [f for f in FIELDS if not agrees[f]]


def duplicates(relationships):
    """Groups of positions that share a parent and a building."""
    groups = defaultdict(list)
    for i, r in enumerate(relationships):
        groups[(r.parent.lower(), r.building)].append(i)
    return [g for g in groups.values() if len(g) > 1]
