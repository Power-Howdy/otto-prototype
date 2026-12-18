"""HubSpot sync (PRD §11, FR-8): HubSpot is the system of record for every work email Otto receives.

Rules implemented:
- Dedupe on email (search first; on create-conflict, search again and patch).
- Never overwrite names, owner or lifecycle stage: fill blanks only. Otto-prefixed fields are Otto's.
- Note on the timeline, follow-up task for the owner, optional 'Otto leads' list membership.
- Any HTTP failure raises, so the outbox retries it.
"""
from __future__ import annotations

import logging
import time
from typing import Protocol

import httpx

log = logging.getLogger("otto.hubspot")

FILL_BLANK_ONLY = {"firstname", "lastname", "jobtitle", "lifecyclestage", "hubspot_owner_id", "otto_first_session_at"}
OTTO_PROPERTIES = [
    # name, label, type, fieldType
    ("otto_lead_source", "Otto lead source", "string", "text"),
    ("otto_channel", "Otto channel", "enumeration", "select"),
    ("otto_verification_status", "Otto verification status", "enumeration", "select"),
    ("otto_consent", "Otto consent to follow up", "bool", "booleancheckbox"),
    ("otto_consent_at", "Otto consent timestamp", "datetime", "date"),
    ("otto_first_session_at", "Otto first session", "datetime", "date"),
    ("otto_last_session_at", "Otto last session", "datetime", "date"),
    ("otto_intent_score", "Otto intent score", "number", "number"),
    ("otto_offerings_of_interest", "Otto offerings of interest", "string", "text"),
    ("otto_conflict_blinded", "Otto conflict-blinded (BD only)", "bool", "booleancheckbox"),
    ("otto_pricing_interest", "Otto pricing interest", "bool", "booleancheckbox"),
]


class CRM(Protocol):
    def upsert_contact(self, p: dict) -> tuple[str, bool]: ...  # (id, created)
    def add_note(self, email: str, body: str) -> None: ...
    def add_task(self, email: str, subject: str, body: str, owner_id: str | None) -> None: ...


def contact_properties(p: dict) -> dict:
    """Maps an Otto lead payload to HubSpot contact properties."""
    props = {
        "email": p["email"],
        "otto_lead_source": "Otto",
        "otto_channel": p.get("channel"),
        "otto_verification_status": p.get("verification_status"),
        "otto_last_session_at": p.get("session_at"),
        "otto_first_session_at": p.get("session_at"),
        "lifecyclestage": "lead",
    }
    if p.get("consent") is not None:
        props["otto_consent"] = "true" if p["consent"] else "false"
        props["otto_consent_at"] = p.get("consent_at")
    for src, dst in (("firstname", "firstname"), ("lastname", "lastname"), ("jobtitle", "jobtitle"),
                     ("owner_id", "hubspot_owner_id"), ("intent_score", "otto_intent_score"),
                     ("offerings", "otto_offerings_of_interest")):
        if p.get(src) not in (None, ""):
            props[dst] = p[src]
    for flag in ("conflict_blinded", "pricing_interest"):
        if p.get(flag) is not None:
            props[f"otto_{flag}"] = "true" if p[flag] else "false"
    return {k: (str(v) if not isinstance(v, str) else v) for k, v in props.items() if v is not None}


def merge_for_update(existing: dict, new: dict) -> dict:
    out = {}
    for k, v in new.items():
        if k == "email":
            continue
        if k in FILL_BLANK_ONLY and existing.get(k):
            continue
        out[k] = v
    return out


class HubSpotCRM:
    def __init__(self, token: str, list_id: str = "", client: httpx.Client | None = None):
        self.list_id = list_id
        self.http = client or httpx.Client(base_url="https://api.hubapi.com", timeout=10)
        self.http.headers["Authorization"] = f"Bearer {token}"

    def _req(self, method: str, url: str, **kw) -> httpx.Response:
        r = self.http.request(method, url, **kw)
        if r.status_code >= 400:
            raise RuntimeError(f"HubSpot {method} {url} -> {r.status_code}: {r.text[:300]}")
        return r

    def _find(self, email: str) -> dict | None:
        r = self._req("POST", "/crm/v3/objects/contacts/search", json={
            "filterGroups": [{"filters": [{"propertyName": "email", "operator": "EQ", "value": email}]}],
            "properties": sorted(FILL_BLANK_ONLY | {"email"}), "limit": 1})
        res = r.json().get("results", [])
        return res[0] if res else None

    def upsert_contact(self, p: dict) -> tuple[str, bool]:
        props = contact_properties(p)
        found = self._find(p["email"])
        created = False
        if found:
            cid = found["id"]
            patch = merge_for_update(found.get("properties", {}), props)
            if patch:
                self._req("PATCH", f"/crm/v3/objects/contacts/{cid}", json={"properties": patch})
        else:
            r = self.http.post("/crm/v3/objects/contacts", json={"properties": props})
            if r.status_code == 409:  # created concurrently - fall back to update
                found = self._find(p["email"])
                if not found:
                    raise RuntimeError("HubSpot conflict but contact not found")
                cid = found["id"]
                self._req("PATCH", f"/crm/v3/objects/contacts/{cid}",
                          json={"properties": merge_for_update(found.get("properties", {}), props)})
            elif r.status_code >= 400:
                raise RuntimeError(f"HubSpot create contact -> {r.status_code}: {r.text[:300]}")
            else:
                cid = r.json()["id"]
                created = True
        if self.list_id:
            self._req("PUT", f"/crm/v3/lists/{self.list_id}/memberships/add", json=[cid])
        return cid, created

    def _contact_id(self, email: str) -> str:
        found = self._find(email)
        if not found:
            raise RuntimeError(f"contact {email} not in HubSpot yet")  # retried after upsert lands
        return found["id"]

    def add_note(self, email: str, body: str) -> None:
        cid = self._contact_id(email)
        self._req("POST", "/crm/v3/objects/notes", json={
            "properties": {"hs_timestamp": str(int(time.time() * 1000)), "hs_note_body": body},
            "associations": [{"to": {"id": cid}, "types": [
                {"associationCategory": "HUBSPOT_DEFINED", "associationTypeId": 202}]}]})

    def add_task(self, email: str, subject: str, body: str, owner_id: str | None) -> None:
        cid = self._contact_id(email)
        props = {"hs_timestamp": str(int(time.time() * 1000) + 86400000), "hs_task_subject": subject,
                 "hs_task_body": body, "hs_task_status": "NOT_STARTED", "hs_task_priority": "HIGH"}
        if owner_id:
            props["hubspot_owner_id"] = owner_id
        self._req("POST", "/crm/v3/objects/tasks", json={
            "properties": props,
            "associations": [{"to": {"id": cid}, "types": [
                {"associationCategory": "HUBSPOT_DEFINED", "associationTypeId": 204}]}]})


class MockCRM:
    """In-memory CRM with the same merge rules, for demos and tests."""

    def __init__(self):
        self.contacts: dict[str, dict] = {}
        self.notes: list[tuple[str, str]] = []
        self.tasks: list[dict] = []

    def upsert_contact(self, p: dict) -> tuple[str, bool]:
        props = contact_properties(p)
        email = p["email"]
        created = email not in self.contacts
        if not created:
            self.contacts[email].update(merge_for_update(self.contacts[email], props))
        else:
            self.contacts[email] = props
        log.info("[mock CRM] upsert %s %s", email, {k: v for k, v in props.items() if k.startswith("otto_")})
        return email, created

    def add_note(self, email: str, body: str) -> None:
        self.notes.append((email, body))

    def add_task(self, email: str, subject: str, body: str, owner_id: str | None) -> None:
        self.tasks.append({"email": email, "subject": subject, "owner": owner_id})
