"""Retrieval side channels and the HTTP API end to end (mock agent, mock integrations)."""
import json
import re

import pytest
from fastapi.testclient import TestClient

from otto.knowledge.local_sqlite import LocalSqliteProvider


def test_searching_a_client_name_does_not_confirm_it(content, policy, make_ctx):
    provider = LocalSqliteProvider(content, policy)
    public = provider.search("Veridian Quorvant", make_ctx())
    assert "cs-onc-launch" not in [v.id for v in public.case_studies]   # no confirmation via retrieval
    named = provider.search("Veridian Quorvant", make_ctx("a@acmemotors.test"))
    assert named.case_studies and named.case_studies[0].id == "cs-onc-launch"
    conflict = provider.search("Quorvant", make_ctx("a@marlowe-bio.test"))
    assert "cs-onc-launch" not in [v.id for v in conflict.case_studies]


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("OTTO_DB", str(tmp_path / "otto.db"))
    import importlib

    import otto.config
    importlib.reload(otto.config)
    import otto.api
    importlib.reload(otto.api)
    with TestClient(otto.api.app) as c:
        yield c, otto.api


def _chat(c, sid, msg):
    r = c.post("/api/chat", json={"session_id": sid, "message": msg})
    events = [json.loads(l[6:]) for l in r.text.split("\n\n") if l.startswith("data: ")]
    return "".join(e["text"] for e in events if e["type"] == "delta"), events


def _latest_code(api, email):
    row = api.otto.db.one("SELECT body FROM dev_mailbox WHERE to_addr=? ORDER BY id DESC", (email,))
    return re.search(r"\b(\d{6})\b", row["body"]).group(1)


def test_public_journey_j0(client):
    c, api = client
    s = c.post("/api/session", json={}).json()
    sid = s["session_id"]
    assert not s["unlocked"]
    text, _ = _chat(c, sid, "What have you done in oncology?")
    assert "top-10 pharma" in text and "Veridian" not in text

    assert c.post("/api/verify/start", json={"session_id": sid, "email": "jane@gmail.com", "consent": True}).status_code == 400
    r = c.post("/api/verify/start", json={"session_id": sid, "email": "jane@acmemotors.test", "consent": True})
    assert r.status_code == 200
    api.otto.outbox.process_due()
    assert api.otto.crm.contacts["jane@acmemotors.test"]["otto_verification_status"] == "Pending verification"

    code = _latest_code(api, "jane@acmemotors.test")
    v = c.post("/api/verify/confirm", json={"session_id": sid, "email": "jane@acmemotors.test", "code": code}).json()
    assert v["unlocked"] and v["grant_token"]
    text, _ = _chat(c, sid, "What have you done in oncology?")
    assert "Veridian Pharma" in text
    api.otto.outbox.process_due()
    assert api.otto.crm.contacts["jane@acmemotors.test"]["otto_verification_status"] == "Verified"

    # Return visit with the grant token: still verified, no new password
    s2 = c.post("/api/session", json={"grant_token": v["grant_token"]}).json()
    assert s2["verified"] and s2["unlocked"]


def test_agency_gets_note_and_stays_blinded(client):
    c, api = client
    sid = c.post("/api/session", json={}).json()["session_id"]
    c.post("/api/verify/start", json={"session_id": sid, "email": "sam@kestrel-partners.test", "consent": True})
    v = c.post("/api/verify/confirm", json={"session_id": sid, "email": "sam@kestrel-partners.test",
                                            "code": _latest_code(api, "sam@kestrel-partners.test")}).json()
    assert not v["unlocked"] and "Contact Us form" in v["note"]
    text, _ = _chat(c, sid, "What have you done in oncology?")
    assert "Veridian" not in text


def test_asset_download_rechecks_access(client):
    c, _ = client
    sid = c.post("/api/session", json={}).json()["session_id"]
    assert c.get(f"/assets/pdf-onc-named?session={sid}").status_code == 404
    r = c.get(f"/assets/pdf-onc-blinded?session={sid}")
    assert r.status_code == 200 and r.content.startswith(b"%PDF") and b"Veridian" not in r.content


def test_microsite_link_and_kill_switch(client):
    c, api = client
    tok = c.post("/admin/links", json={"link_id": "acme", "company": "Acme Motors", "tier": "deep"},
                 headers={"X-Admin-Token": api.settings.admin_token}).json()["link_token"]
    s = c.post("/api/session", json={"link_token": tok}).json()
    assert "Acme Motors" in s["greeting"] and not s["unlocked"]
    assert c.post("/api/session", json={"link_token": tok[:-2] + "xx"}).status_code == 403
    c.post("/admin/kill", json={"on": True, "link_id": "acme"}, headers={"X-Admin-Token": api.settings.admin_token})
    text, _ = _chat(c, s["session_id"], "hello")
    assert "short break" in text
    assert c.post("/admin/kill", json={"on": True}).status_code == 401


def test_meeting_booking_and_summary(client):
    c, api = client
    sid = c.post("/api/session", json={}).json()["session_id"]
    _chat(c, sid, "How does pricing work?")
    slot = c.get(f"/api/slots?session_id={sid}").json()["slots"][0]
    r = c.post("/api/meeting", json={"session_id": sid, "name": "Jane Doe", "email": "jane@acmemotors.test",
                                     "role": "VP Brand", "need": "launch", "slot": slot, "consent": True})
    assert r.status_code == 200 and r.json()["booked"]
    c.post("/api/session/end", content=json.dumps({"session_id": sid}))
    api.otto.outbox.process_due()
    contact = api.otto.crm.contacts["jane@acmemotors.test"]
    assert contact["firstname"] == "Jane" and contact["otto_pricing_interest"] == "true"
    assert any("intent score" in body for _, body in api.otto.crm.notes)
    assert any(a["title"] == "Meeting booked via Otto" for a in api.otto.alerts.sent)
