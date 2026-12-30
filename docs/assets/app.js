import { Exchange, Server, Switchboard, TakeTurns } from "./router.js";
import { SIM } from "./data.js";

const $ = s => document.querySelector(s), $$ = s => [...document.querySelectorAll(s)], still = matchMedia("(prefers-reduced-motion: reduce)").matches;
const el = (tag, cls, text) => { const e = document.createElement(tag); if (cls) e.className = cls; if (text !== undefined) e.textContent = text; return e; };

/* ---- the exchange ---- */
(() => {
  const N = 4, SMALL = 64, CALLS = 22, NAMES = ["Ada", "Bell", "Cleo", "Dot"];
  // Each kind of caller shares long instructions. A server that has just read them can skip them.
  const KINDS = [["Travel desk", "#58c4b8", 26], ["Bank helper", "#f2a33a", 34], ["Homework tutor", "#e8697d", 22], ["Code helper", "#8fa8f5", 40], ["Recipe book", "#b7d15c", 18]];
  const servers = () => Array.from({ length: N }, () => new Server({ room: 92, speed: 860, write: 90, drag: 0, block: SMALL })), router = () => new Switchboard(N, { room: 92, speed: 860, block: SMALL, learnFrom: 300 });
  const callers = $("#callers"), lines = $("#lines"), say = $("#say"), cab = $("#cabinet"), cv = $("#cords"), g = cv.getContext("2d");
  let mode = "auto", x, asked, waiting, sel, next, nextAt, clock, cords = [], drag = null, seed = 1, over = false, on = true;
  const rnd = () => (seed = (seed * 48271) % 2147483647) / 2147483647;

  const rows = NAMES.map((n, s) => {
    const b = el("button", "line"), jack = el("span", "jack"), box = el("div"), top = el("div", "top"), mem = el("div", "mem"), read = el("div", "read"), wait = el("span", "wait"); b.type = "button";
    top.append(el("b", "", `${s + 1}. ${n}`), wait); for (let i = 0; i < 12; i++) mem.append(el("i")); box.append(top, mem, read); b.append(jack, box); b.onclick = () => plug(s); lines.append(b); return { b, jack, mem, read, wait };
  });
  lines.after(el("p", "key", "The upper strip is what each server remembers. The lower one is what it still has to read."));

  const start = m => {
    mode = m; over = false; x = new Exchange(router(), servers()); x.real = 0; asked = []; waiting = []; cords = []; sel = null; next = 0; nextAt = 0.4; seed = 1 + Math.floor(Math.random() * 1e6); callers.replaceChildren(); $("#score").hidden = true;
    $("#take").textContent = m === "you" ? "Start again" : "Take over"; say.textContent = m === "you" ? "You're the operator. Click a server, press 1 to 4, or drag a caller's cord across." : "The router is on duty. Watch where it sends each colour, then take over and try to beat it.";
  };
  const arrive = () => {
    const k = rnd() < 0.72 ? Math.floor(rnd() * 3) : 3 + Math.floor(rnd() * 2), [name, color, shared] = KINDS[k], fresh = 3 + Math.floor(rnd() * rnd() * 34), id = next++;
    const a = { id, k, name, color, shared, fresh, prompt: [...Array.from({ length: shared }, (_, i) => k * 1000 + i), ...Array.from({ length: fresh }, (_, i) => 1e6 + id * 1000 + i)], tokens: (shared + fresh) * SMALL, reply: 40 };
    const b = el("button", "call new"), box = el("div"), len = el("div", "len"), one = el("i"), two = el("i"); b.type = "button"; one.style.cssText = `width:${shared * 1.35}%;background:${color}`; two.style.width = `${fresh * 1.35}%`; len.append(one, two); box.append(el("b", "", name), len); b.append(box, el("span", "jack"));
    b.setAttribute("aria-label", `${name}, ${fresh > 14 ? "long" : "short"} new message`); a.b = b; b.onclick = () => { if (mode === "you") choose(a); }; b.onpointerdown = e => { if (mode === "you" && e.pointerType !== "touch") { choose(a); drag = { a, x: e.clientX, y: e.clientY, moved: false }; } }; callers.append(b); waiting.push(a); if (!sel) choose(a);
  };
  const choose = a => { sel = a; waiting.forEach(w => w.b.classList.toggle("on", w === a && mode === "you")); };
  const at = e => { const r = e.getBoundingClientRect(), c = cab.getBoundingClientRect(); return [r.left - c.left + r.width / 2 - cab.clientLeft, r.top - c.top + r.height / 2 - cab.clientTop]; };
  const plug = (s, a = sel) => {
    if (!a || a.at !== undefined) return; const p = at(a.b.querySelector(".jack")), q = at(rows[s].jack); x.now = clock; x.ask(a, s); asked.push({ a, t: clock });
    waiting = waiting.filter(w => w !== a); a.b.remove(); cords.push(cord(a, p, q)); if (sel === a) { sel = null; if (waiting[0]) choose(waiting[0]); }
  };
  addEventListener("pointermove", e => { if (!drag) return; drag.x = e.clientX; drag.y = e.clientY; drag.moved = true; rows.forEach(r => { const b = r.b.getBoundingClientRect(); r.b.classList.toggle("over", e.clientX > b.left - 30 && e.clientX < b.right && e.clientY > b.top && e.clientY < b.bottom); }); });
  addEventListener("pointerup", () => { if (!drag) return; const s = rows.findIndex(r => r.b.classList.contains("over")), d = drag; drag = null; rows.forEach(r => r.b.classList.remove("over")); if (d.moved && s >= 0) plug(s, d.a); });
  addEventListener("keydown", e => { const s = "1234".indexOf(e.key); if (mode === "you" && s >= 0 && e.key && !e.metaKey && !e.ctrlKey && on) plug(s); });

  /* cords are little chains of points that swing and settle */
  const cord = (a, p, q) => { const n = 16, slack = 1.12 + Math.random() * 0.12, pts = Array.from({ length: n }, (_, i) => { const k = i / (n - 1), px = p[0] + (q[0] - p[0]) * k, py = p[1] + (q[1] - p[1]) * k + 60 * Math.sin(k * Math.PI); return [px, py, px, py]; }); return { a, p, q, pts, rest: slack * Math.hypot(q[0] - p[0], q[1] - p[1]) / (n - 1), fade: 1 }; };
  const swing = (c, dt) => {
    const P = c.pts, last = P.length - 1; for (const o of P) { const vx = (o[0] - o[2]) * 0.985, vy = (o[1] - o[3]) * 0.985; o[2] = o[0]; o[3] = o[1]; o[0] += vx; o[1] += vy + 1500 * dt * dt; }
    for (let k = 0; k < 12; k++) { P[0][0] = c.p[0]; P[0][1] = c.p[1]; if (!c.loose) { P[last][0] = c.q[0]; P[last][1] = c.q[1]; } for (let i = 0; i < last; i++) { const u = P[i], v = P[i + 1], dx = v[0] - u[0], dy = v[1] - u[1], d = Math.hypot(dx, dy) || 1, f = (d - c.rest) / d / 2; if (d > c.rest) { u[0] += dx * f; u[1] += dy * f; v[0] -= dx * f; v[1] -= dy * f; } } }
  };
  const stroke = (P, color, fade) => {
    g.globalAlpha = fade; g.lineCap = g.lineJoin = "round"; for (const [w, c, o] of [[10, "#0006", 5], [8, color, 0], [2, "#ffffff55", -2]]) { g.strokeStyle = c; g.lineWidth = w; g.beginPath(); g.moveTo(P[0][0], P[0][1] + o); for (let i = 1; i < P.length - 1; i++) g.quadraticCurveTo(P[i][0], P[i][1] + o, (P[i][0] + P[i + 1][0]) / 2, (P[i][1] + P[i + 1][1]) / 2 + o); g.lineTo(P.at(-1)[0], P.at(-1)[1] + o); g.stroke(); }
    for (const e of [P[0], P.at(-1)]) { g.fillStyle = "#f3cf83"; g.beginPath(); g.arc(e[0], e[1], 9, 0, 7); g.fill(); g.fillStyle = "#6d4a14"; g.beginPath(); g.arc(e[0], e[1], 3.5, 0, 7); g.fill(); } g.globalAlpha = 1;
  };

  const pop = a => { const [, py] = at(rows[a.server].jack), e = el("div", "pop", `answered in ${a.wait.toFixed(1)} s`); e.style.right = "34px"; e.style.top = `${py - 6}px`; cab.append(e); setTimeout(() => e.remove(), 1500); };
  const paint = () => rows.forEach((r, s) => {
    const v = x.servers[s], kinds = KINDS.map((k, i) => v.has(Array.from({ length: k[2] }, (_, j) => i * 1000 + j)) / v.room), other = Math.max(0, v.memory.size / v.room - kinds.reduce((a, b) => a + b, 0)); let i = 0;
    const cells = [...r.mem.children]; kinds.forEach((k, c) => { for (let n = Math.round(k * 12); n > 0 && i < 12; n--) cells[i++].style.background = KINDS[c][1]; }); for (let n = Math.round(other * 12); n > 0 && i < 12; n--) cells[i++].style.background = "#a88a84"; while (i < 12) cells[i++].style.background = "";
    const jobs = [...(v.reading ? [v.reading] : []), ...v.queue]; let left = 0; while (r.read.children.length > jobs.length) r.read.lastChild.remove(); while (r.read.children.length < jobs.length) r.read.append(el("span"));
    jobs.forEach((a, j) => { const t = a === v.reading ? Math.max(0, a.until - clock) : Math.max(1, a.tokens - Math.min(Math.max(v.has(a.prompt), jobs.slice(0, j).some(b => b.k === a.k) ? a.shared : 0) * SMALL, a.tokens - 1)) / v.speed; left += t; r.read.children[j].style.width = `${Math.min(60, t * 13)}%`; r.read.children[j].style.background = a.color; });
    r.wait.textContent = jobs.length ? `${left.toFixed(1)} s to read` : "free"; r.jack.style.boxShadow = v.reading ? "0 0 14px 4px #ffcf6b" : "";
  });

  const finish = () => {
    over = true; const mean = d => d.reduce((s, a) => s + a.wait, 0) / d.length;
    const rerun = p => { const y = new Exchange(p, servers()), list = asked.map(({ a, t }) => ({ id: a.id, prompt: a.prompt, tokens: a.tokens, reply: a.reply, t })); list.forEach(a => y.add(a.t, "ask", a, 0)); y.to(1e6); return mean(list); };
    const mine = mean(x.done), it = rerun(router()), turns = rerun(new TakeTurns(N)), box = $("#score"); if (mode !== "you") { say.textContent = `The router's average wait was ${mine.toFixed(1)} seconds. Taking turns would have made it ${turns.toFixed(1)}. Your go?`; setTimeout(() => { if (mode === "auto" && over) start("auto"); }, 7000); return; }
    box.replaceChildren(...[[mine, "You"], [it, "Switchboard, on the same calls"], [turns, "Taking turns"]].map(([v, t]) => { const d = el("div"); d.append(el("b", "", `${v.toFixed(1)} s`), el("span", "", t)); return d; })); box.hidden = false;
    say.textContent = mine <= it * 1.01 ? "You matched or beat it. It has to guess what each server remembers. You could see." : mine < turns ? "Better than taking turns, but the router was quicker. Watch for a server that already has the caller's colour." : "Tough shift. Try matching the caller's colour to what a server remembers, unless its queue is long.";
  };
  let last = 0; const tick = now => {
    requestAnimationFrame(tick); const dt = Math.min(0.04, (now - last) / 1000); last = now; if (!on || document.hidden) return; const W = cab.clientWidth, H = cab.clientHeight, d = Math.min(2, devicePixelRatio || 1); if (cv.width !== Math.round(W * d) || cv.height !== Math.round(H * d)) { cv.width = Math.round(W * d); cv.height = Math.round(H * d); cords.forEach(c => { c.q = at(rows[c.a.server].jack); }); } g.setTransform(d, 0, 0, d, 0, 0); g.clearRect(0, 0, W, H);
    if (!over) {
      clock += dt; const before = x.done.length; x.to(clock); x.done.slice(before).forEach(a => { pop(a); const c = cords.find(c => c.a === a); if (c) c.loose = true; });
      if (next < CALLS && clock >= nextAt && waiting.length < 5) { arrive(); nextAt = clock + (mode === "you" ? 1.15 : 0.95) * (0.4 + rnd() * 1.2); }
      if (mode === "auto") waiting.filter(a => clock - (a.seen ??= clock) > 0.55).forEach(a => { x.now = clock; plug(x.policy.pick(a), a); });
      waiting.forEach(a => { if (clock - (a.seen ??= clock) > 1.2) a.b.classList.remove("new"); }); paint(); if (next >= CALLS && !waiting.length && x.done.length === CALLS) finish();
    }
    for (const c of cords) { if (c.loose) { c.fade -= dt * 1.6; c.rest *= 1 - dt * 3.4; } swing(c, dt || 0.016); if (c.fade > 0) stroke(c.pts, c.a.color, c.fade); } cords = cords.filter(c => c.fade > 0);
    if (drag?.moved) { const r = cab.getBoundingClientRect(), p = at(drag.a.b.querySelector(".jack")), q = [drag.x - r.left - cab.clientLeft, drag.y - r.top - cab.clientTop], P = Array.from({ length: 12 }, (_, i) => { const k = i / 11; return [p[0] + (q[0] - p[0]) * k, p[1] + (q[1] - p[1]) * k + 46 * Math.sin(k * Math.PI)]; }); stroke(P, drag.a.color, 1); }
  };
  $("#take").onclick = () => { clock = 0; start("you"); }; $("#auto").onclick = () => { clock = 0; start("auto"); };
  new IntersectionObserver(([e]) => { on = e.isIntersecting; }).observe(cab); clock = 0; start("auto"); requestAnimationFrame(t => { last = t; tick(t); });
})();

/* ---- real traffic ---- */
(() => {
  const LABEL = { "take turns": "Taking turns", "least busy": "Fewest people waiting", sticky: "Same text, same server", "cache first": "Usual recipe", "least work": "Least reading waiting", Switchboard: "Switchboard", "all-seeing": "If servers told us everything" };
  const where = $("#where"), bars = $("#bars"), S = Object.keys(SIM.chat); let log = "chat", sit = S[0];
  const list = Object.keys(LABEL).map(k => { const r = el("div", `bar${k === "Switchboard" ? " us" : k === "all-seeing" ? " top" : ""}`), d = el("div"), i = el("i"), b = el("b"); d.append(i); r.append(el("span", "", LABEL[k]), d, b); bars.append(r); return [k, i, b]; });
  const draw = () => { const v = SIM[log][sit], top = Math.min(30, Math.max(...Object.values(v))); list.forEach(([k, i, b]) => { i.style.width = `${Math.min(100, 100 * v[k] / top)}%`; b.textContent = v[k] >= 60 ? `${Math.round(v[k] / 60)} min` : `${v[k].toFixed(1)} s`; }); };
  S.forEach(s => { const b = el("button", "", s[0].toUpperCase() + s.slice(1)); b.type = "button"; b.setAttribute("aria-pressed", s === sit); b.onclick = () => { sit = s; [...where.children].forEach(q => q.setAttribute("aria-pressed", q === b)); draw(); }; where.append(b); });
  $$("[data-log]").forEach(b => { b.onclick = () => { log = b.dataset.log; $$("[data-log]").forEach(q => q.setAttribute("aria-pressed", q === b)); draw(); }; });
  new IntersectionObserver(([e], o) => { if (e.isIntersecting) { draw(); o.disconnect(); } }, { threshold: 0.2 }).observe(bars);
})();
