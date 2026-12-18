/* Otto embeddable widget. One script tag, no dependencies:
 *   <script src="https://otto.example/widget/otto.js" data-link="SIGNED_LINK_TOKEN" defer></script>
 * Renders in a shadow root so host-page CSS (Squarespace, meetprompt.com) can't break it.
 * All server text is inserted with textContent; the only markup parsed is **bold** and [case-id] chips.
 */
(function () {
  "use strict";
  const script = document.currentScript;
  const API = (script && script.dataset.api) || new URL(script.src).origin;
  const LINK = (script && script.dataset.link) || new URLSearchParams(location.search).get("link") || null;
  const OPEN = script && script.dataset.open === "true";
  const GRANT_KEY = "otto_grant";

  const STYLES = `
  :host{all:initial}
  *{box-sizing:border-box;font-family:"Inter",system-ui,-apple-system,"Segoe UI",sans-serif}
  .launch{position:fixed;right:24px;bottom:24px;height:56px;padding:0 22px;border-radius:28px;border:0;background:#0b0b0c;color:#fff;
    font-size:15px;font-weight:600;letter-spacing:.2px;cursor:pointer;box-shadow:0 8px 24px rgba(0,0,0,.22);z-index:2147483000;display:flex;gap:10px;align-items:center}
  .launch:focus-visible,button:focus-visible,input:focus-visible,textarea:focus-visible{outline:3px solid #3d5afe;outline-offset:2px}
  .dot{width:10px;height:10px;border-radius:50%;background:#3d5afe;box-shadow:0 0 0 4px rgba(61,90,254,.25)}
  .panel{position:fixed;right:24px;bottom:24px;width:420px;max-width:calc(100vw - 24px);height:min(680px,calc(100vh - 48px));background:#fff;color:#0b0b0c;
    border-radius:16px;box-shadow:0 24px 64px rgba(0,0,0,.28);display:none;flex-direction:column;overflow:hidden;z-index:2147483001;border:1px solid #e6e6e8}
  .panel.open{display:flex}
  header{display:flex;align-items:center;gap:10px;padding:14px 16px;border-bottom:1px solid #eee;background:#0b0b0c;color:#fff}
  header .t{flex:1;line-height:1.2} header .t b{font-size:15px} header .t small{display:block;font-size:12px;opacity:.7}
  .chip{font-size:11px;padding:4px 8px;border-radius:99px;background:#2a2a2e;color:#ddd;white-space:nowrap}
  .chip.on{background:#3d5afe;color:#fff}
  .icon{background:none;border:0;color:inherit;cursor:pointer;font-size:18px;padding:4px 6px;border-radius:6px}
  .log{flex:1;overflow-y:auto;padding:16px;display:flex;flex-direction:column;gap:12px;background:#fafafa}
  .msg{max-width:92%;font-size:14.5px;line-height:1.5}
  .msg.user{align-self:flex-end;background:#0b0b0c;color:#fff;padding:10px 14px;border-radius:14px 14px 4px 14px}
  .msg.otto{align-self:flex-start;background:#fff;border:1px solid #ececee;padding:12px 14px;border-radius:14px 14px 14px 4px}
  .msg.otto p{margin:0 0 8px} .msg.otto p:last-child{margin:0}
  .cite{display:inline-block;font-size:11px;padding:1px 6px;border-radius:6px;background:#eef0ff;color:#2a3ad6;cursor:pointer;border:0;vertical-align:1px}
  .cards{display:flex;flex-direction:column;gap:8px;margin-top:10px}
  .card{border:1px solid #e6e6e8;border-radius:10px;padding:10px 12px;background:#fff}
  .card h4{margin:0 0 4px;font-size:13.5px} .card .meta{font-size:11.5px;color:#666;margin-bottom:4px}
  .card .out{font-size:12.5px;color:#333} .card.hl{box-shadow:0 0 0 2px #3d5afe}
  .tag{display:inline-block;font-size:10.5px;padding:1px 6px;border-radius:5px;background:#f0f0f2;color:#555;margin-right:4px}
  .tag.b{background:#fff4e5;color:#8a5300}
  .chart{border:1px solid #e6e6e8;border-radius:10px;background:#fff;padding:12px;margin:10px 0 0}
  .chart h5{margin:0 0 6px;font-size:14px} .chart .src{font-size:11px;color:#777;margin-top:6px}
  .stat{font-size:40px;font-weight:700;letter-spacing:-1px}
  .asset{display:flex;gap:10px;align-items:center;border:1px solid #e6e6e8;border-radius:10px;padding:10px 12px;margin-top:10px;background:#fff}
  .asset .ic{width:36px;height:44px;border-radius:4px;background:#0b0b0c;color:#fff;font-size:10px;display:flex;align-items:center;justify-content:center;font-weight:700}
  .asset .grow{flex:1;font-size:13px} .asset small{display:block;color:#777}
  .btn{background:#0b0b0c;color:#fff;border:0;border-radius:8px;padding:8px 12px;font-size:13px;cursor:pointer}
  .btn.ghost{background:#fff;color:#0b0b0c;border:1px solid #d6d6da}
  .btn:disabled{opacity:.5;cursor:default}
  .form{border:1px solid #e6e6e8;border-radius:12px;padding:12px;background:#fff;display:flex;flex-direction:column;gap:8px;margin-top:10px;font-size:13px}
  .form label{display:flex;flex-direction:column;gap:4px;font-weight:600;font-size:12px}
  .form input,.form textarea{font:inherit;font-weight:400;font-size:14px;padding:8px 10px;border:1px solid #d6d6da;border-radius:8px}
  .form .ck{flex-direction:row;align-items:flex-start;gap:8px;font-weight:400;color:#444}
  .form .err{color:#b00020;font-size:12.5px} .form .ok{color:#1b6e2d;font-size:12.5px}
  .slots{display:flex;flex-wrap:wrap;gap:6px}
  .starters{display:flex;flex-wrap:wrap;gap:6px}
  .starters button{background:#fff;border:1px solid #d6d6da;border-radius:99px;padding:6px 10px;font-size:12.5px;cursor:pointer}
  footer{border-top:1px solid #eee;padding:10px 12px;background:#fff}
  .row{display:flex;gap:8px;align-items:flex-end}
  textarea.in{flex:1;resize:none;font:inherit;font-size:14.5px;border:1px solid #d6d6da;border-radius:10px;padding:10px 12px;max-height:120px}
  .mic{width:42px;height:42px;border-radius:50%;border:1px solid #d6d6da;background:#fff;cursor:pointer;font-size:18px}
  .mic.listening{background:#3d5afe;color:#fff;border-color:#3d5afe;animation:p 1.2s infinite}
  .mic.speaking{background:#0b0b0c;color:#fff}
  @keyframes p{0%{box-shadow:0 0 0 0 rgba(61,90,254,.5)}100%{box-shadow:0 0 0 12px rgba(61,90,254,0)}}
  .send{height:42px}
  .fine{font-size:11px;color:#888;margin-top:6px;display:flex;justify-content:space-between;gap:8px}
  .fine a{color:#555}
  .typing{font-size:13px;color:#888}
  .modal{position:fixed;inset:0;background:rgba(0,0,0,.6);display:flex;align-items:center;justify-content:center;z-index:2147483002}
  .modal .box{background:#fff;width:min(860px,94vw);height:min(86vh,900px);border-radius:12px;display:flex;flex-direction:column;overflow:hidden}
  .modal .bar{display:flex;align-items:center;gap:8px;padding:10px 12px;border-bottom:1px solid #eee}
  .modal .bar b{flex:1}
  .modal iframe{flex:1;border:0;width:100%}
  .video{margin-top:10px;border:1px solid #e6e6e8;border-radius:10px;overflow:hidden;background:#fff}
  .video .ph{aspect-ratio:16/9;background:#0b0b0c;color:#fff;display:flex;align-items:center;justify-content:center;flex-direction:column;gap:6px;font-size:13px;text-align:center;padding:12px}
  .video .meta{padding:8px 12px;font-size:12.5px}
  .video details{padding:0 12px 10px;font-size:12.5px;color:#444}
  @media (max-width:520px){.panel{right:0;bottom:0;width:100vw;height:100vh;max-width:100vw;border-radius:0}}
  `;

  // ---------- tiny DOM helper ----------
  function h(tag, attrs, ...kids) {
    const el = document.createElement(tag);
    for (const [k, v] of Object.entries(attrs || {})) {
      if (v == null || v === false) continue;
      if (k === "class") el.className = v;
      else if (k.startsWith("on")) el.addEventListener(k.slice(2), v);
      else el.setAttribute(k, v === true ? "" : v);
    }
    for (const k of kids.flat()) if (k != null) el.append(k.nodeType ? k : document.createTextNode(String(k)));
    return el;
  }

  const host = h("div", { id: "otto-root" });
  document.body.append(host);
  const root = host.attachShadow({ mode: "open" });
  root.append(h("style", {}, STYLES));

  const state = { sid: null, busy: false, verified: false, unlocked: false, email: null, privacy: "#", contact: "#",
                  voice: false, speaking: false, consentVoice: false, pendingEmail: null };

  // ---------- layout ----------
  const statusChip = h("span", { class: "chip" }, "Client names hidden");
  const log = h("div", { class: "log", role: "log", "aria-live": "polite", "aria-label": "Conversation with Otto" });
  const input = h("textarea", { class: "in", rows: "1", placeholder: "Ask about our work…", "aria-label": "Message Otto" });
  const micBtn = h("button", { class: "mic", title: "Talk to Otto", "aria-label": "Start voice conversation", onclick: toggleVoice }, "🎙");
  const sendBtn = h("button", { class: "btn send", onclick: () => send(input.value) }, "Send");
  const panel = h("section", { class: "panel", role: "dialog", "aria-label": "Otto, /prompt's AI agent" },
    h("header", {},
      h("div", { class: "t" }, h("b", {}, "Otto"), h("small", {}, "/prompt's AI agent")),
      statusChip,
      h("button", { class: "icon", title: "Email me what we discussed", "aria-label": "Email me what we discussed", onclick: materialsForm }, "✉"),
      h("button", { class: "icon", title: "Close", "aria-label": "Close Otto", onclick: () => toggle(false) }, "✕")),
    log,
    h("footer", {},
      h("div", { class: "row" }, input, micBtn, sendBtn),
      h("div", { class: "fine" },
        h("span", {}, "AI agent. Answers come only from /prompt's approved work."),
        h("a", { href: "#", target: "_blank", rel: "noopener", class: "privacy" }, "Privacy"))));
  const launch = h("button", { class: "launch", "aria-label": "Open Otto, /prompt's AI agent", onclick: () => toggle(true) },
    h("span", { class: "dot" }), "Ask Otto");
  root.append(launch, panel);

  input.addEventListener("keydown", (e) => {
    if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); send(input.value); }
  });
  input.addEventListener("input", () => { input.style.height = "auto"; input.style.height = Math.min(input.scrollHeight, 120) + "px"; });
  panel.addEventListener("keydown", (e) => { if (e.key === "Escape") toggle(false); });

  function toggle(open) {
    panel.classList.toggle("open", open);
    launch.style.display = open ? "none" : "flex";
    if (open) { if (!state.sid) start(); setTimeout(() => input.focus(), 50); }
  }
  function scroll() { log.scrollTop = log.scrollHeight; }
  function setStatus() {
    statusChip.textContent = state.unlocked ? "Client names unlocked" : state.verified ? "Verified · blinded" : "Client names hidden";
    statusChip.classList.toggle("on", state.unlocked);
  }

  async function api(path, body) {
    const r = await fetch(API + path, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
    const data = await r.json().catch(() => ({}));
    if (!r.ok) throw new Error(data.error || "Something went wrong. Please try again.");
    return data;
  }

  // ---------- session ----------
  async function start() {
    try {
      const d = await api("/api/session", { link_token: LINK, grant_token: localStorage.getItem(GRANT_KEY) });
      Object.assign(state, { sid: d.session_id, verified: d.verified, unlocked: d.unlocked, email: d.email,
                             privacy: d.privacy_url, contact: d.contact_url });
      root.querySelector(".privacy").href = d.privacy_url;
      setStatus();
      const m = ottoMsg();
      addText(m.body, d.greeting + (d.verified ? ` Welcome back. You're verified as ${d.email}.` : ""));
      if (d.killed) addText(m.body, "Otto is paused right now.");
      m.body.append(h("div", { class: "starters" }, d.starters.map((q) => h("button", { onclick: () => send(q) }, q))));
    } catch (e) { ottoMsg().body.append(e.message); }
  }
  window.addEventListener("pagehide", () => {
    if (state.sid) navigator.sendBeacon(API + "/api/session/end", JSON.stringify({ session_id: state.sid }));
  });

  // ---------- messages ----------
  function userMsg(text) { log.append(h("div", { class: "msg user" }, text)); scroll(); }
  function ottoMsg() {
    const body = h("div", {});
    const el = h("div", { class: "msg otto" }, body);
    log.append(el); scroll();
    return { el, body };
  }
  // Minimal, safe formatting: paragraphs, **bold**, [case-id] citation chips.
  function addText(container, text) {
    container.textContent = "";
    for (const para of text.split(/\n{2,}/)) {
      if (!para.trim()) continue;
      const p = h("p", {});
      for (const part of para.split(/(\*\*[^*]+\*\*|\[[a-z0-9-]+\])/g)) {
        if (!part) continue;
        if (part.startsWith("**")) p.append(h("strong", {}, part.slice(2, -2)));
        else if (/^\[[a-z0-9-]+\]$/.test(part)) {
          const id = part.slice(1, -1);
          p.append(h("button", { class: "cite", title: "Show case study", onclick: () => highlight(id) }, "case study"));
        } else p.append(part);
      }
      container.append(p);
    }
  }
  function highlight(id) {
    const card = [...root.querySelectorAll(`.card[data-id="${CSS.escape(id)}"]`)].pop();
    if (card) { card.scrollIntoView({ behavior: "smooth", block: "center" }); card.classList.add("hl"); setTimeout(() => card.classList.remove("hl"), 1600); }
  }

  async function send(text) {
    text = (text || "").trim();
    if (!text || state.busy || !state.sid) return;
    stopSpeaking();
    input.value = ""; input.style.height = "auto";
    userMsg(text);
    state.busy = true; sendBtn.disabled = true;
    const m = ottoMsg();
    const textEl = h("div", {}, h("span", { class: "typing" }, "Otto is thinking…"));
    const extras = h("div", {});
    m.body.append(textEl, extras);
    let full = "";
    const spoken = [];
    try {
      const r = await fetch(API + "/api/chat", { method: "POST", headers: { "Content-Type": "application/json" },
                                                 body: JSON.stringify({ session_id: state.sid, message: text }) });
      if (!r.ok || !r.body) throw new Error((await r.json().catch(() => ({}))).error || "Connection problem.");
      const reader = r.body.getReader(); const dec = new TextDecoder(); let buf = "";
      for (;;) {
        const { value, done } = await reader.read();
        if (done) break;
        buf += dec.decode(value, { stream: true });
        let i;
        while ((i = buf.indexOf("\n\n")) >= 0) {
          const line = buf.slice(0, i); buf = buf.slice(i + 2);
          if (!line.startsWith("data: ")) continue;
          const ev = JSON.parse(line.slice(6));
          if (ev.type === "delta") { full += ev.text; addText(textEl, full); }
          else if (ev.type === "cards") extras.append(renderCards(ev.items));
          else if (ev.type === "chart") { extras.append(renderChart(ev.spec)); spoken.push(ev.spec.headline); }
          else if (ev.type === "pdf") { extras.append(renderPdf(ev.asset)); spoken.push("I've put the PDF on your screen."); }
          else if (ev.type === "video") { extras.append(renderVideo(ev.asset)); spoken.push("The video is on your screen."); }
          else if (ev.type === "action") extras.append(ev.action === "verify" ? verifyForm() : meetingForm());
          scroll();
        }
      }
    } catch (e) { addText(textEl, e.message); }
    state.busy = false; sendBtn.disabled = false;
    if (state.voice) speak(full, spoken);
  }

  // ---------- rich content ----------
  function renderCards(items) {
    return h("div", { class: "cards" }, items.map((c) => h("div", { class: "card", "data-id": c.id },
      h("h4", {}, c.title),
      h("div", { class: "meta" }, c.named ? `${c.client}${c.brand ? " · " + c.brand : ""}` : c.client, " · ", c.sector),
      h("div", {}, c.named ? null : h("span", { class: "tag b" }, "Client blinded"), c.offerings.map((o) => h("span", { class: "tag" }, o))),
      h("div", { class: "out" }, c.outcome))));
  }

  function fmt(v, unit) {
    const n = Number.isInteger(v) ? String(v) : String(+v.toFixed(2));
    return unit.startsWith("$") ? `$${n}${unit.slice(1)}` : `${n}${unit}`;
  }
  function renderChart(spec) {
    const box = h("figure", { class: "chart", role: "img", "aria-label": `${spec.headline}. ${spec.points.map((p) => p.label + " " + fmt(p.value, spec.unit)).join(", ")}` },
      h("h5", {}, spec.headline));
    const NS = "http://www.w3.org/2000/svg";
    const W = 360, H = 170, pad = 28;
    if (spec.type === "stat") {
      box.append(h("div", { class: "stat" }, fmt(spec.points[0].value, spec.unit)), h("div", { class: "src" }, spec.metric_label));
    } else {
      const svg = document.createElementNS(NS, "svg");
      svg.setAttribute("viewBox", `0 0 ${W} ${H}`); svg.setAttribute("width", "100%");
      const vals = spec.points.map((p) => p.value);
      const max = Math.max(...vals.map(Math.abs)) * 1.15 || 1;
      const y = (v) => H - pad - (Math.max(v, 0) / max) * (H - pad * 2);
      const add = (tag, attrs, text) => { const e = document.createElementNS(NS, tag); for (const k in attrs) e.setAttribute(k, attrs[k]); if (text != null) e.textContent = text; svg.append(e); return e; };
      add("line", { x1: 8, x2: W - 8, y1: H - pad, y2: H - pad, stroke: "#ddd" });
      const n = spec.points.length, slot = (W - 16) / n;
      if (spec.type === "bar") {
        spec.points.forEach((p, i) => {
          const x = 8 + i * slot + slot * 0.2, w = slot * 0.6, last = i === n - 1;
          add("rect", { x, y: y(p.value), width: w, height: H - pad - y(p.value), rx: 3, fill: last ? "#3d5afe" : "#c9cbd3" });
          add("text", { x: x + w / 2, y: y(p.value) - 6, "text-anchor": "middle", "font-size": 13, "font-weight": 600, fill: "#111" }, fmt(p.value, spec.unit));
          add("text", { x: x + w / 2, y: H - 8, "text-anchor": "middle", "font-size": 11, fill: "#666" }, p.label);
        });
      } else {
        const xs = (i) => 8 + slot / 2 + i * slot;
        add("polyline", { points: spec.points.map((p, i) => `${xs(i)},${y(p.value)}`).join(" "), fill: "none", stroke: "#3d5afe", "stroke-width": 3 });
        spec.points.forEach((p, i) => {
          add("circle", { cx: xs(i), cy: y(p.value), r: 4, fill: "#3d5afe" });
          add("text", { x: xs(i), y: y(p.value) - 9, "text-anchor": "middle", "font-size": 12, "font-weight": 600, fill: "#111" }, fmt(p.value, spec.unit));
          add("text", { x: xs(i), y: H - 8, "text-anchor": "middle", "font-size": 11, fill: "#666" }, p.label);
        });
      }
      box.append(svg);
    }
    box.append(h("figcaption", { class: "src" }, spec.source + (spec.illustrative ? " · Illustrative" : "")));
    return box;
  }

  function renderPdf(a) {
    const url = API + a.url;
    return h("div", { class: "asset" }, h("div", { class: "ic" }, "PDF"),
      h("div", { class: "grow" }, a.title, h("small", {}, `${a.description}${a.pages ? " · " + a.pages + " page" + (a.pages > 1 ? "s" : "") : ""}`)),
      h("button", { class: "btn", onclick: () => openPdf(a.title, url) }, "Open"));
  }
  function openPdf(title, url) {
    const close = () => modal.remove();
    const modal = h("div", { class: "modal", role: "dialog", "aria-label": title, onclick: (e) => { if (e.target === modal) close(); } },
      h("div", { class: "box" },
        h("div", { class: "bar" }, h("b", {}, title), h("a", { class: "btn ghost", href: url, download: "" }, "Download"),
          h("button", { class: "btn", onclick: close }, "Close")),
        h("iframe", { src: url, title })));
    root.append(modal);
  }

  function renderVideo(a) {
    stopSpeaking();
    const player = a.url
      ? h("iframe", { src: `${a.url}#t=${a.start || 0}s`, allow: "fullscreen; picture-in-picture", style: "aspect-ratio:16/9;width:100%;border:0", title: a.title })
      : h("div", { class: "ph" }, h("b", {}, "▶ " + a.title), `Demo placeholder: in the build this is a private, domain-restricted Vimeo embed with captions${a.start ? `, starting at ${a.start}s` : ""}.`);
    return h("div", { class: "video" }, player,
      h("div", { class: "meta" }, "Chapters: ", a.chapters.map((c) => `${c.title} (${Math.floor(c.start_seconds / 60)}:${String(c.start_seconds % 60).padStart(2, "0")})`).join(" · ")),
      h("details", {}, h("summary", {}, "Transcript"), a.transcript));
  }

  // ---------- forms ----------
  function field(label, attrs) { const i = h("input", attrs); return [h("label", {}, label, i), i]; }
  function consentBox(text) {
    const c = h("input", { type: "checkbox" });
    const privacy = h("a", { href: state.privacy, target: "_blank", rel: "noopener" }, "privacy notice");
    return [h("label", { class: "ck" }, c, h("span", {}, text, " See our ", privacy, ".")), c];
  }

  function verifyForm() {
    if (state.verified) return null;
    const box = h("form", { class: "form" });
    const msg = h("div", { "aria-live": "polite" });
    const [emailL, email] = field("Work email", { type: "email", autocomplete: "email", required: true, placeholder: "you@company.com" });
    const [consentL, consent] = consentBox("I agree /prompt may email me this password and follow up.");
    const btn = h("button", { class: "btn", type: "submit" }, "Send password");
    box.append(h("div", {}, "Enter your work email and I'll send you a password to see client names."), emailL, consentL, btn, msg);
    box.addEventListener("submit", async (e) => {
      e.preventDefault(); btn.disabled = true; msg.className = ""; msg.textContent = "";
      try {
        const d = await api("/api/verify/start", { session_id: state.sid, email: email.value, consent: consent.checked });
        state.pendingEmail = email.value.trim();
        box.replaceWith(codeForm(d.message));
      } catch (err) { msg.className = "err"; msg.textContent = err.message; btn.disabled = false; }
    });
    return box;
  }
  function codeForm(note) {
    const box = h("form", { class: "form" });
    const msg = h("div", { "aria-live": "polite" });
    const [codeL, code] = field("Password from your email", { inputmode: "numeric", autocomplete: "one-time-code", maxlength: "8", required: true });
    const btn = h("button", { class: "btn", type: "submit" }, "Unlock");
    const resend = h("button", { class: "btn ghost", type: "button", onclick: async () => {
      try { await api("/api/verify/start", { session_id: state.sid, email: state.pendingEmail, consent: true }); msg.className = "ok"; msg.textContent = "Sent again."; }
      catch (err) { msg.className = "err"; msg.textContent = err.message; } } }, "Resend");
    box.append(h("div", { class: "ok" }, note), codeL, h("div", { class: "row" }, btn, resend), msg);
    box.addEventListener("submit", async (e) => {
      e.preventDefault(); btn.disabled = true;
      try {
        const d = await api("/api/verify/confirm", { session_id: state.sid, email: state.pendingEmail, code: code.value });
        localStorage.setItem(GRANT_KEY, d.grant_token);
        Object.assign(state, { verified: true, unlocked: d.unlocked, email: state.pendingEmail }); setStatus();
        const done = h("div", { class: "form" });
        if (d.note) done.append(h("div", {}, d.note), h("a", { class: "btn ghost", href: d.contact_url, target: "_blank", rel: "noopener" }, "Contact Us"));
        else done.append(h("div", { class: "ok" }, "You're verified. I'll show client names where I can from now on."),
                         h("button", { class: "btn ghost", type: "button", onclick: () => send("Show me that again with client names") }, "Show me again"));
        box.replaceWith(done);
      } catch (err) { msg.className = "err"; msg.textContent = err.message; btn.disabled = false; }
    });
    return box;
  }

  function meetingForm() {
    const box = h("form", { class: "form" });
    const msg = h("div", { "aria-live": "polite" });
    const [nameL, name] = field("Name", { autocomplete: "name", required: true });
    const [emailL, email] = field("Work email", { type: "email", autocomplete: "email", required: true, value: state.email || "" });
    const [roleL, role] = field("Role", { autocomplete: "organization-title" });
    const needL = h("label", {}, "What would you like to discuss?", h("textarea", { rows: "2" }));
    const need = needL.querySelector("textarea");
    const [consentL, consent] = consentBox("I agree /prompt may contact me about this meeting.");
    const slotsBox = h("div", { class: "slots" }, h("span", { class: "typing" }, "Loading times…"));
    let slot = null;
    const btn = h("button", { class: "btn", type: "submit" }, "Book meeting");
    box.append(h("div", {}, "Pick a time with our team (US Eastern):"), slotsBox, nameL, emailL, roleL, needL, consentL, btn, msg);
    fetch(`${API}/api/slots?session_id=${encodeURIComponent(state.sid)}`).then((r) => r.json()).then((d) => {
      slotsBox.textContent = "";
      d.slots.forEach((s) => {
        const label = new Date(s).toLocaleString([], { weekday: "short", month: "short", day: "numeric", hour: "numeric", minute: "2-digit", timeZone: "America/New_York" });
        const b = h("button", { class: "btn ghost", type: "button", "aria-pressed": "false", onclick: () => {
          slot = s; slotsBox.querySelectorAll("button").forEach((x) => { x.className = "btn ghost"; x.setAttribute("aria-pressed", "false"); });
          b.className = "btn"; b.setAttribute("aria-pressed", "true"); } }, label);
        slotsBox.append(b);
      });
    });
    box.addEventListener("submit", async (e) => {
      e.preventDefault();
      if (!slot) { msg.className = "err"; msg.textContent = "Please pick a time."; return; }
      btn.disabled = true;
      try {
        const d = await api("/api/meeting", { session_id: state.sid, name: name.value, email: email.value, role: role.value,
                                              need: need.value, slot, consent: consent.checked });
        box.replaceWith(h("div", { class: "form" }, h("div", { class: "ok" }, `Booked. A calendar invite with a Teams link is on its way.`)));
      } catch (err) { msg.className = "err"; msg.textContent = err.message; btn.disabled = false; }
    });
    return box;
  }

  function materialsForm() {
    const m = ottoMsg();
    const box = h("form", { class: "form" });
    const msg = h("div", { "aria-live": "polite" });
    const [emailL, email] = field("Work email", { type: "email", required: true, value: state.email || "" });
    const [consentL, consent] = consentBox("I agree /prompt may email me these materials and follow up.");
    const btn = h("button", { class: "btn", type: "submit" }, "Email me the case studies");
    box.append(h("div", {}, "I'll email you the case studies we've discussed."), emailL, consentL, btn, msg);
    box.addEventListener("submit", async (e) => {
      e.preventDefault(); btn.disabled = true;
      try { const d = await api("/api/materials", { session_id: state.sid, email: email.value, consent: consent.checked });
            box.replaceWith(h("div", { class: "form" }, h("div", { class: "ok" }, `Sent ${d.count} case stud${d.count === 1 ? "y" : "ies"} to your inbox.`))); }
      catch (err) { msg.className = "err"; msg.textContent = err.message; btn.disabled = false; }
    });
    m.body.append(box); scroll();
  }

  // ---------- voice (browser speech for the prototype; managed WebRTC voice platform in the build) ----------
  const SR = window.SpeechRecognition || window.webkitSpeechRecognition;
  let rec = null;
  if (!SR) { micBtn.title = "Voice needs Chrome, Edge or Safari"; }
  function toggleVoice() {
    if (!SR) { ottoMsg().body.append("Voice isn't supported in this browser. Try Chrome, Edge or Safari, or keep typing."); return; }
    if (!state.consentVoice) {
      state.consentVoice = true;
      ottoMsg().body.append("Voice mode: your speech is turned into text, which appears in this chat. Otto doesn't store audio, only the transcript.");
    }
    state.voice = !state.voice;
    if (state.voice) listen(false); else { rec && rec.abort(); stopSpeaking(); micBtn.className = "mic"; }
  }
  function listen(barge) {
    if (!state.voice || state.listening) return;
    if (!barge) stopSpeaking();
    rec = new SR(); rec.lang = "en-US"; rec.interimResults = true; rec.continuous = false;
    state.listening = true;
    if (!state.speaking) micBtn.className = "mic listening";
    micBtn.setAttribute("aria-label", "Listening. Click to stop voice.");
    let finalText = "";
    rec.onresult = (e) => {
      stopSpeaking(); // barge-in: the visitor talked over Otto, so Otto stops within one result event
      micBtn.className = "mic listening";
      let interim = "";
      for (const r of e.results) (r.isFinal ? (finalText = r[0].transcript) : (interim += r[0].transcript));
      input.value = finalText || interim;
    };
    rec.onerror = () => { state.listening = false; micBtn.className = "mic"; };
    rec.onend = () => {
      state.listening = false;
      if (!state.speaking) micBtn.className = "mic";
      if (finalText) send(finalText);
      else if (state.voice && !state.busy && !state.speaking) setTimeout(() => listen(false), 300);
    };
    try { rec.start(); } catch (_) { state.listening = false; }
  }
  function speakable(text) {
    return text.replace(/\*\*/g, "").replace(/\s*\[[a-z0-9-]+\]/g, "").replace(/\n+/g, " ");
  }
  function speak(text, extras) {
    if (!("speechSynthesis" in window)) return listen(false);
    const u = new SpeechSynthesisUtterance([speakable(text), ...extras].join(" "));
    u.lang = "en-US"; u.rate = 1.03;
    state.speaking = true; micBtn.className = "mic speaking";
    u.onend = () => { state.speaking = false; micBtn.className = "mic"; listen(false); };
    speechSynthesis.speak(u);
    // Barge-in: keep listening while Otto speaks so the visitor can interrupt.
    setTimeout(() => { if (state.speaking && state.voice) listen(true); }, 600);
  }
  function stopSpeaking() {
    if ("speechSynthesis" in window && speechSynthesis.speaking) speechSynthesis.cancel();
    state.speaking = false;
  }

  if (OPEN) toggle(true);
})();
