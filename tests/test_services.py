"""Verification, charts, output guard, HubSpot rules and the outbox."""
import json
import time

import httpx
import pytest

from otto.access.verification import VerificationError, VerificationService
from otto.agent.redact import StreamRedactor
from otto.charts import build_chart, headline_ok, pricing_chart, verify_chart
from otto.config import Settings
from otto.integrations.hubspot import HubSpotCRM, MockCRM, contact_properties, merge_for_update
from otto.integrations.outbox import MAX_AGE_SECONDS, Outbox


# ---------------- verification ----------------
@pytest.fixture
def ver(db, content):
    return VerificationService(db, content, Settings())


@pytest.mark.parametrize("email,code", [("jane@gmail.com", "free_domain"), ("x@mailinator.com", "disposable_domain"),
                                        ("not-an-email", "invalid"), ("a@OUTLOOK.com", "free_domain")])
def test_rejects_bad_emails(ver, email, code):
    with pytest.raises(VerificationError) as e:
        ver.issue(email, "s1")
    assert e.value.code == code


def test_code_round_trip_and_reuse(ver):
    issued = ver.issue("Jane@Acmemotors.test", "s1")
    assert issued.email == "jane@acmemotors.test" and len(issued.code) == 6
    assert ver.confirm("jane@acmemotors.test", issued.code, "s1") == "acmemotors.test"
    assert ver.confirm("jane@acmemotors.test", issued.code, "s2")  # reusable on return visits


def test_code_is_tied_to_email(ver):
    a = ver.issue("a@acmemotors.test", "s1")
    ver.issue("b@acmemotors.test", "s1")
    with pytest.raises(VerificationError):
        ver.confirm("b@acmemotors.test", a.code if a.code != "000000" else "111111", "s1")


def test_code_not_stored_in_plain_text(ver, db):
    issued = ver.issue("a@acmemotors.test", "s1")
    row = db.one("SELECT * FROM verification WHERE email=?", ("a@acmemotors.test",))
    assert issued.code not in json.dumps(dict(row))


def test_guess_rate_limit(ver):
    ver.issue("a@acmemotors.test", "s1")
    for _ in range(5):
        with pytest.raises(VerificationError) as e:
            ver.confirm("a@acmemotors.test", "999999x", "s1")
        assert e.value.code in ("wrong_code",)
    with pytest.raises(VerificationError) as e:
        ver.confirm("a@acmemotors.test", "999999", "s1")
    assert e.value.code == "rate_limited"


def test_request_rate_limit(ver):
    for _ in range(5):
        ver.issue("a@acmemotors.test", "s1")
    with pytest.raises(VerificationError) as e:
        ver.issue("a@acmemotors.test", "s1")
    assert e.value.code == "rate_limited"


# ---------------- charts ----------------
def test_chart_values_come_from_source(policy, make_ctx):
    v = policy.view(policy.content.case_studies["cs-onc-launch"], make_ctx())
    spec = build_chart(v, "sov", "line", "Share of voice roughly doubled")
    assert [p.value for p in spec.points] == [18, 24, 31, 37]
    assert spec.headline == "Share of voice roughly doubled"
    assert "top-10 pharma" in spec.source and "Veridian" not in spec.source
    assert verify_chart(spec, v)


def test_chart_headline_with_invented_number_is_replaced(policy, make_ctx):
    v = policy.view(policy.content.case_studies["cs-onc-launch"], make_ctx())
    spec = build_chart(v, "sov", "bar", "Share of voice up 300%")
    assert "300" not in spec.headline and verify_chart(spec, v)


def test_chart_respects_metric_tier_and_approval(policy, make_ctx):
    from otto.charts import ChartError
    onc = policy.view(policy.content.case_studies["cs-onc-launch"], make_ctx("a@acmemotors.test"))
    with pytest.raises(ChartError):
        build_chart(onc, "rx_intent", "bar", None)  # T2 metric, T1 visitor
    pc = policy.view(policy.content.case_studies["cs-personal-care"], make_ctx("a@acmemotors.test", deep=True))
    with pytest.raises(ChartError):
        build_chart(pc, "retail_sales", "bar", None)  # not approved for external use


def test_pricing_chart_is_illustrative():
    spec = pricing_chart()
    assert spec.illustrative and [p.value for p in spec.points] == [50, 100, 150]


def test_headline_ok_accepts_baseline_delta(policy, make_ctx):
    v = policy.view(policy.content.case_studies["cs-corp-reputation"], make_ctx())
    m = v.metrics[0]
    assert headline_ok("Reputation index up 13 points, from 61 to 74", m)
    assert not headline_ok("Reputation index up 20 points", m)


# ---------------- output guard ----------------
def test_stream_redactor_catches_split_names():
    r = StreamRedactor({"Veridian Pharma": "that company", "Quorvant": "that brand"})
    chunks = ["Is it Veri", "dian Phar", "ma? Or Quor", "vant", " maybe."]
    out = "".join(r.feed(c) for c in chunks) + r.flush()
    assert out == "Is it that company? Or that brand maybe."
    assert len(r.hits) == 2


# ---------------- HubSpot rules ----------------
def test_fill_blanks_only():
    existing = {"firstname": "Janet", "lifecyclestage": "opportunity", "hubspot_owner_id": "42", "jobtitle": ""}
    new = contact_properties({"email": "j@x.test", "firstname": "Jane", "jobtitle": "VP Brand", "owner_id": "7",
                              "verification_status": "Verified", "channel": "Public site", "session_at": "1"})
    patch = merge_for_update(existing, new)
    assert "firstname" not in patch and "lifecyclestage" not in patch and "hubspot_owner_id" not in patch
    assert patch["jobtitle"] == "VP Brand" and patch["otto_verification_status"] == "Verified"


def test_mock_crm_dedupes_on_email():
    crm = MockCRM()
    assert crm.upsert_contact({"email": "j@x.test", "verification_status": "Pending verification"})[1] is True
    assert crm.upsert_contact({"email": "j@x.test", "verification_status": "Verified"})[1] is False
    assert len(crm.contacts) == 1 and crm.contacts["j@x.test"]["otto_verification_status"] == "Verified"


def test_hubspot_http_flow_creates_then_updates():
    calls = []
    store = {}

    def handler(req: httpx.Request) -> httpx.Response:
        body = json.loads(req.content) if req.content else None
        calls.append((req.method, req.url.path))
        assert req.headers["Authorization"] == "Bearer tok"
        if req.url.path.endswith("/contacts/search"):
            email = body["filterGroups"][0]["filters"][0]["value"]
            res = [{"id": "101", "properties": store[email]}] if email in store else []
            return httpx.Response(200, json={"results": res})
        if req.method == "POST" and req.url.path == "/crm/v3/objects/contacts":
            store[body["properties"]["email"]] = body["properties"]
            return httpx.Response(201, json={"id": "101"})
        if req.method == "PATCH":
            store["j@x.test"].update(body["properties"])
            return httpx.Response(200, json={"id": "101"})
        return httpx.Response(200, json={})

    client = httpx.Client(base_url="https://api.hubapi.com", transport=httpx.MockTransport(handler))
    crm = HubSpotCRM("tok", list_id="9", client=client)
    assert crm.upsert_contact({"email": "j@x.test", "firstname": "Jane", "verification_status": "Pending verification"}) == ("101", True)
    assert crm.upsert_contact({"email": "j@x.test", "firstname": "Janet", "verification_status": "Verified"}) == ("101", False)
    assert store["j@x.test"]["firstname"] == "Jane"           # not overwritten
    assert store["j@x.test"]["otto_verification_status"] == "Verified"
    assert ("PUT", "/crm/v3/lists/9/memberships/add") in calls
    crm.add_note("j@x.test", "summary")
    assert ("POST", "/crm/v3/objects/notes") in calls


def test_hubspot_error_raises_for_retry():
    client = httpx.Client(base_url="https://api.hubapi.com",
                          transport=httpx.MockTransport(lambda r: httpx.Response(503, text="down")))
    with pytest.raises(RuntimeError):
        HubSpotCRM("tok", client=client).upsert_contact({"email": "j@x.test"})


# ---------------- outbox ----------------
def test_outbox_retries_until_success(db):
    attempts = []

    def flaky(p):
        attempts.append(p)
        if len(attempts) < 3:
            raise RuntimeError("HubSpot unavailable")

    ob = Outbox(db)
    ob.register("crm.upsert", flaky)
    ob.enqueue("crm.upsert", {"email": "j@x.test"})
    now = time.time()
    for i in range(5):
        ob.process_due(now + i * 1000)
    assert len(attempts) == 3 and ob.stats() == {"done": 1}


def test_outbox_dead_after_24h_alerts_admin(db):
    dead = []
    ob = Outbox(db, on_dead=dead.append)
    ob.register("crm.upsert", lambda p: (_ for _ in ()).throw(RuntimeError("down")))
    ob.enqueue("crm.upsert", {"email": "j@x.test"})
    ob.process_due(time.time() + MAX_AGE_SECONDS + 1)
    assert ob.stats() == {"dead": 1} and dead and dead[0]["kind"] == "crm.upsert"
