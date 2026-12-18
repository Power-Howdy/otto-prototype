"""HTTP API + static widget/demo hosting.

Run:  .venv/Scripts/python -m uvicorn otto.api:app --port 8000
"""
from __future__ import annotations

import html
import json
import logging
import time
from contextlib import asynccontextmanager

from fastapi import FastAPI, Header, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, RedirectResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from . import tokens
from .access.context import apply_verified_email
from .access.verification import VerificationError
from .agent import copy
from .config import ASSET_DIR, ROOT, settings
from .models import Tier
from .service import Otto

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(levelname)s %(message)s")
log = logging.getLogger("otto.api")
otto: Otto | None = None


@asynccontextmanager
async def lifespan(_app: FastAPI):
    global otto
    otto = Otto(settings, start_workers=True)
    log.info("Otto ready: llm=%s crm=%s mail=%s teams=%s", settings.llm_mode, type(otto.crm).__name__,
             type(otto.mailer).__name__, type(otto.alerts).__name__)
    yield
    otto.outbox.stop()


app = FastAPI(title="Otto prototype", lifespan=lifespan)
# The widget is embedded on meetprompt.com and Squarespace microsites. Lock this down per environment.
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"])
app.mount("/widget", StaticFiles(directory=ROOT / "widget"), name="widget")
app.mount("/demo", StaticFiles(directory=ROOT / "demo", html=True), name="demo")


def O() -> Otto:
    assert otto is not None
    return otto


def _session(sid: str):
    s = O().get_session(sid)
    if not s:
        raise HTTPException(404, "Session expired. Please reload the page.")
    return s


class SessionIn(BaseModel):
    link_token: str | None = None
    grant_token: str | None = None


@app.get("/")
def root():
    return RedirectResponse("/demo/")


@app.post("/api/session")
def create_session(body: SessionIn):
    fields: dict = {}
    if body.link_token:
        link = tokens.verify(body.link_token, settings.signing_secret)
        if not link:
            raise HTTPException(403, "This link has expired. Please ask your /prompt contact for a new one.")
        fields = {"channel": "microsite", "link_id": link["link_id"], "prospect_company": link.get("company"),
                  "sector_hint": link.get("sector"), "bd_owner": link.get("bd_owner"),
                  "featured": link.get("featured", []),
                  "link_tier_cap": Tier.DEEP if link.get("tier") == "deep" else Tier.VERIFIED}
    sess = O().new_session(fields)
    if body.grant_token:  # return visit within 30 days: same person, no new password needed
        grant = tokens.verify(body.grant_token, settings.signing_secret)
        if grant and grant.get("email"):
            sess.ctx = apply_verified_email(sess.ctx, grant["email"], O().enricher)
    ctx = sess.ctx
    return {
        "session_id": sess.id, "greeting": copy.greeting(ctx.prospect_company),
        "starters": copy.STARTERS.get(ctx.sector_hint, copy.STARTERS[None]),
        "verified": ctx.verified, "unlocked": ctx.tier > Tier.PUBLIC, "email": ctx.email,
        "privacy_url": settings.privacy_url, "contact_url": settings.contact_us_url,
        "killed": O().killed(sess), "llm_mode": settings.llm_mode,
    }


class ChatIn(BaseModel):
    session_id: str
    message: str


@app.post("/api/chat")
def chat(body: ChatIn):
    sess = _session(body.session_id)

    def sse():
        if O().killed(sess):
            yield f"data: {json.dumps({'type': 'delta', 'text': copy.KILL_SWITCH})}\n\n"
            yield f"data: {json.dumps({'type': 'done'})}\n\n"
            return
        if not sess.alerted_start:  # BD sees every conversation (FR-12)
            sess.alerted_start = True
            O()._alert(sess, "New Otto conversation", {"First question": body.message[:200]})
        try:
            for ev in O().orchestrator.respond(sess, body.message):
                yield f"data: {json.dumps(ev)}\n\n"
        except Exception:  # noqa: BLE001
            log.exception("chat failed")
            yield f"data: {json.dumps({'type': 'delta', 'text': copy.NOT_IN_KB})}\n\n"
            yield f"data: {json.dumps({'type': 'done'})}\n\n"

    return StreamingResponse(sse(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


class VerifyStartIn(BaseModel):
    session_id: str
    email: str
    consent: bool = False


@app.post("/api/verify/start")
def verify_start(body: VerifyStartIn):
    sess = _session(body.session_id)
    if not body.consent:
        raise HTTPException(400, "Please tick the box so we can send the password and follow up.")
    try:
        O().start_verification(sess, body.email, body.consent)
    except VerificationError as e:
        raise HTTPException(400, e.message)
    return {"sent": True, "message": "Check your inbox. The password should arrive within a minute."}


class VerifyConfirmIn(BaseModel):
    session_id: str
    email: str
    code: str


@app.post("/api/verify/confirm")
def verify_confirm(body: VerifyConfirmIn):
    sess = _session(body.session_id)
    try:
        result = O().confirm_verification(sess, body.email, body.code)
    except VerificationError as e:
        raise HTTPException(400, e.message)
    result["grant_token"] = tokens.sign({"email": sess.ctx.email}, settings.signing_secret,
                                        settings.code_ttl_days * 86400)
    return result


@app.get("/api/slots")
def slots(session_id: str):
    sess = _session(session_id)
    return {"slots": O().calendar.slots(sess.ctx.bd_owner)}


class MeetingIn(BaseModel):
    session_id: str
    name: str
    email: str
    role: str = ""
    company: str = ""
    need: str = ""
    slot: str
    consent: bool = False


@app.post("/api/meeting")
def meeting(body: MeetingIn):
    sess = _session(body.session_id)
    if not body.consent:
        raise HTTPException(400, "Please tick the consent box so we can confirm the meeting.")
    try:
        ev = O().book_meeting(sess, body.model_dump())
    except (VerificationError, ValueError) as e:
        raise HTTPException(400, getattr(e, "message", str(e)))
    return {"booked": True, "slot": ev["slot"], "join_url": ev["join_url"]}


class MaterialsIn(BaseModel):
    session_id: str
    email: str
    consent: bool = False


@app.post("/api/materials")
def materials(body: MaterialsIn):
    sess = _session(body.session_id)
    if not body.consent:
        raise HTTPException(400, "Please tick the consent box so we can email you.")
    try:
        return O().send_materials(sess, body.email, body.consent)
    except VerificationError as e:
        raise HTTPException(400, e.message)


@app.post("/api/session/end")
async def end_session(request: Request):
    try:  # sendBeacon posts text/plain
        data = json.loads(await request.body() or b"{}")
    except ValueError:
        data = {}
    sess = O().get_session(data.get("session_id", ""))
    if sess:
        O().end_session(sess)
    return {"ok": True}


@app.get("/assets/{asset_id}")
def asset(asset_id: str, session: str):
    """Re-checks tier, blinding and conflict rules on every download."""
    sess = _session(session)
    for v in O().policy.visible_views(sess.ctx):
        if any(a.id == asset_id for a in v.assets):
            a = O().content.assets[asset_id]
            if a.type == "pdf" and a.file and (ASSET_DIR / a.file).exists():
                sess.stats.pdfs.add(asset_id)
                return FileResponse(ASSET_DIR / a.file, media_type="application/pdf",
                                    headers={"Content-Disposition": f'inline; filename="{a.file}"'})
    raise HTTPException(404, "Not available.")


# ---------------- admin (SSO in the real build) ----------------
def _admin(token: str | None):
    if token != settings.admin_token:
        raise HTTPException(401, "Admin token required")


class KillIn(BaseModel):
    on: bool
    link_id: str | None = None


@app.post("/admin/kill")
def kill(body: KillIn, x_admin_token: str | None = Header(None)):
    _admin(x_admin_token)
    key = f"kill:link:{body.link_id}" if body.link_id else "kill:global"
    O().db.set_switch(key, "1" if body.on else "0")
    return {"key": key, "on": body.on}


class LinkIn(BaseModel):
    link_id: str
    company: str
    sector: str | None = None
    tier: str = "standard"   # or "deep"
    bd_owner: str | None = None
    featured: list[str] = []
    days: int = 60


@app.post("/admin/links")
def make_link(body: LinkIn, x_admin_token: str | None = Header(None)):
    _admin(x_admin_token)
    tok = tokens.sign(body.model_dump(exclude={"days"}), settings.signing_secret, body.days * 86400)
    return {"link_token": tok, "demo_url": f"/demo/microsite.html?link={tok}"}


@app.get("/admin/transcripts")
def transcripts(x_admin_token: str | None = Header(None), token: str | None = None):
    _admin(x_admin_token or token)
    rows = O().db.query("SELECT id, created_at, last_at, ended, summary FROM sessions ORDER BY last_at DESC LIMIT 100")
    return [dict(r) for r in rows]


@app.get("/admin/transcripts/{sid}")
def transcript(sid: str, x_admin_token: str | None = Header(None), token: str | None = None):
    _admin(x_admin_token or token)
    rows = O().db.query("SELECT at, role, content, events FROM messages WHERE session_id=? ORDER BY id", (sid,))
    return [dict(r) for r in rows]


@app.get("/admin/audit")
def audit(x_admin_token: str | None = Header(None), token: str | None = None):
    _admin(x_admin_token or token)
    return O().audit.recent()


@app.get("/admin/integrations")
def integrations(x_admin_token: str | None = Header(None), token: str | None = None):
    _admin(x_admin_token or token)
    crm = O().crm
    return {"outbox": O().outbox.stats(),
            "crm_contacts": getattr(crm, "contacts", "live HubSpot"),
            "crm_tasks": getattr(crm, "tasks", None),
            "crm_notes": getattr(crm, "notes", None),
            "teams_alerts": getattr(O().alerts, "sent", "live Teams")}


# ---------------- dev only ----------------
@app.get("/dev/link")
def dev_link(company: str = "Acme Motors", sector: str = "Pharma", tier: str = "deep", featured: str = "cs-onc-launch"):
    """Demo convenience: the same signed token BD would create via /admin/links."""
    if not settings.dev_mode:
        raise HTTPException(404)
    tok = tokens.sign({"link_id": f"demo-{company.lower().replace(' ', '-')}", "company": company, "sector": sector,
                       "tier": tier, "bd_owner": None, "featured": [f for f in featured.split(",") if f]},
                      settings.signing_secret, 7 * 86400)
    return RedirectResponse(f"/demo/microsite.html?link={tok}")


@app.get("/dev/mailbox")
def mailbox():
    if not settings.dev_mode:
        raise HTTPException(404)
    rows = O().db.query("SELECT at, to_addr, subject, body FROM dev_mailbox ORDER BY id DESC LIMIT 20")
    items = "".join(
        f"<article><h3>{html.escape(r['subject'])}</h3><p><b>To:</b> {html.escape(r['to_addr'])} · "
        f"{time.strftime('%H:%M:%S', time.localtime(r['at']))}</p><pre>{html.escape(r['body'])}</pre></article>" for r in rows)
    return HTMLResponse(f"""<!doctype html><meta charset="utf-8"><title>Dev mailbox</title>
<meta http-equiv="refresh" content="3"><style>body{{font:15px system-ui;max-width:720px;margin:2rem auto;padding:0 1rem}}
article{{border:1px solid #ddd;border-radius:8px;padding:1rem;margin:1rem 0}}pre{{white-space:pre-wrap}}</style>
<h1>Dev mailbox</h1><p>Console mailer output (no real email sent). Refreshes every 3s.</p>{items or '<p>Empty.</p>'}""")


@app.exception_handler(HTTPException)
def http_error(_req: Request, exc: HTTPException):
    return JSONResponse({"error": exc.detail}, status_code=exc.status_code)
