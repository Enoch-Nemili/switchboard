/* Switchboard's logic in JavaScript, with the same pretend servers as switchboard/sim.py.
   tests/parity.mjs checks that both languages send every request to the same place. */
export const BLOCK = 512;

const DOUBT = 3; // losses it takes, beyond the exceptions, before we believe a server is full

/** What the router thinks one server remembers. The reasons are in switchboard/beliefs.py. */
export class Belief {
  constructor(room) { this.blocks = new Map(); this.older = new Map(); this.room = room; this.longest = 16; this.seen = []; } // oldest first; true once the server has read it
  remembers(p) { let n = 0; for (const b of p) { if (!this.blocks.has(b)) break; n++; } return n; }
  ages(p) {
    const known = []; for (const b of p) { if (!(this.blocks.get(b) || this.older.get(b))) break; known.push(b); }
    const want = new Set(known), found = new Map(); let i = 0;
    for (const m of [this.blocks, this.older]) { const keys = [...m.keys()]; for (let k = keys.length - 1; k >= 0 && found.size < want.size; k--, i++) if (want.has(keys[k])) found.set(keys[k], i); }
    return known.map(b => found.get(b));
  }
  sent(p) {
    for (let i = p.length - 1; i >= 0; i--) { const b = p[i], was = this.blocks.get(b) || this.older.get(b) || false; this.blocks.delete(b); this.older.delete(b); this.blocks.set(b, was); }
    this.trim();
  }
  read(p) { this.longest = Math.max(this.longest, p.length); for (const b of p) { if (this.blocks.has(b)) this.blocks.set(b, true); else if (this.older.has(b)) this.older.set(b, true); } }
  trim() {
    for (const [k, v] of this.blocks) { if (this.blocks.size <= this.room) break; this.blocks.delete(k); this.older.set(k, v); }
    const space = Math.floor(this.room) - this.blocks.size;
    if (space > 0 && this.older.size) { const back = [...this.older].slice(-space); for (const [k] of back) this.older.delete(k); this.blocks = new Map([...back, ...this.blocks]); }
    for (const k of this.older.keys()) { if (this.older.size <= Math.max(2000, 3 * this.room)) break; this.older.delete(k); }
  }
  told(ages, actual) {
    const n = ages.length;
    if (actual > 0 && n) this.seen.push([ages[Math.min(actual, n) - 1], true]);
    if (actual < n && 2 * actual < n && ages[actual] >= this.longest) this.seen.push([ages[actual], false]);
    this.seen = this.seen.slice(-200);
    let wrong = this.seen.filter(x => !x[1]).length, full = null, fewest = wrong - DOUBT, oldest = 0;
    for (const [age, kept] of [...this.seen].sort((x, y) => y[0] - x[0] || x[1] - y[1])) { wrong += kept ? 1 : -1; if (!kept && wrong < fewest) { full = age; fewest = wrong; } if (kept) oldest = Math.max(oldest, age); }
    this.room = full !== null ? Math.max(this.longest, 0.97 * full) : Math.max(1.002 * this.room, 1 + oldest);
    this.trim();
  }
}

export class TakeTurns {
  constructor(n) { this.n = n; this.turn = 0; this.waiting = Array(n).fill(0); this.running = Array(n).fill(0); }
  pick() { this.turn++; return this.turn % this.n; }
  sent(a, s) { this.waiting[s]++; }
  started(a, s) { this.waiting[s]--; this.running[s]++; }
  finished(a, s) { this.running[s]--; }
}

export class CacheFirst extends TakeTurns {
  constructor(n, { room = 1e9, match = 0.1, gap = 16, ratio = 1.1 } = {}) { super(n); this.beliefs = Array.from({ length: n }, () => new Belief(room)); Object.assign(this, { match, gap, ratio }); }
  pick(a) {
    const load = this.waiting.map((w, i) => w + this.running[i]), hi = Math.max(...load), lo = Math.min(...load);
    if (hi - lo > this.gap && hi > this.ratio * lo) return load.indexOf(lo);
    const got = this.beliefs.map(b => b.remembers(a.prompt)), best = Math.max(...got);
    if (best >= this.match * a.prompt.length) return got.indexOf(best);
    const size = this.beliefs.map(b => b.blocks.size); return size.indexOf(Math.min(...size));
  }
  sent(a, s) { super.sent(a, s); this.beliefs[s].sent(a.prompt); }
}

/** Guesses how long each server would take to start replying, and picks the shortest. */
export class Switchboard extends TakeTurns {
  constructor(n, { room = 4000, speed = 5000, greed = 1, block = BLOCK, learnFrom = 2 * BLOCK } = {}) {
    super(n); this.beliefs = Array.from({ length: n }, () => new Belief(room)); this.speed = Array(n).fill(speed); this.typical = speed; this.timed = 0; this.pace = Array(n).fill(1);
    this.queue = Array.from({ length: n }, () => new Map()); this.expected = new Map(); this.free = Array(n).fill(0); Object.assign(this, { greed, block, learnFrom });
  }
  cost(a, s) {
    const fresh = Math.max(1, a.tokens - this.beliefs[s].remembers(a.prompt) * this.block); let q = 0; for (const t of this.queue[s].values()) q += t;
    return (q + this.greed * fresh) / this.speed[s];
  }
  pick(a) {
    const costs = this.speed.map((_, s) => this.cost(a, s)), best = Math.min(...costs); let win = -1;
    costs.forEach((c, s) => { if (c <= best * 1.02 + 1e-3 && (win < 0 || this.running[s] < this.running[win] || (this.running[s] === this.running[win] && this.beliefs[s].blocks.size < this.beliefs[win].blocks.size))) win = s; });
    return win;
  }
  sent(a, s, now) {
    super.sent(a, s); const b = this.beliefs[s], got = b.remembers(a.prompt);
    this.expected.set(a.id, [b.ages(a.prompt), now]); this.queue[s].set(a.id, Math.max(1, a.tokens - got * this.block)); b.sent(a.prompt);
  }
  started(a, s, now, cached) {
    super.started(a, s); this.queue[s].delete(a.id); const [ages, when] = this.expected.get(a.id); this.expected.delete(a.id); this.beliefs[s].read(a.prompt);
    const read = a.tokens - cached, took = now - Math.max(when, this.free[s]);
    if (read > this.learnFrom && took > 0.01) {
      this.timed++; this.typical += Math.max(0.05, 1 / this.timed) * (read / took - this.typical); // learned together first, so untried servers get a turn
      this.pace[s] += 0.05 * (read / took / this.typical - this.pace[s]); this.speed = this.pace.map(p => this.typical * p);
    }
    this.free[s] = now; this.beliefs[s].told(ages, Math.floor(cached / this.block));
  }
}

export class Server {
  constructor({ room = 800, speed = 8000, write = 40, drag = 0.01, block = BLOCK } = {}) { Object.assign(this, { room, speed, write, drag, block, memory: new Map(), queue: [], reading: null, writing: 0 }); }
  has(p) { let n = 0; for (const b of p) { if (!this.memory.has(b)) break; n++; } return n; }
  keep(p) { for (let i = p.length - 1; i >= 0; i--) { this.memory.delete(p[i]); this.memory.set(p[i], 1); } for (const k of this.memory.keys()) { if (this.memory.size <= this.room) break; this.memory.delete(k); } }
}

/** Steps through time, one event after another. Used by the game and by the parity test. */
export class Exchange {
  constructor(policy, servers) { Object.assign(this, { policy, servers, now: 0, events: [], tick: 0, done: [] }); }
  add(t, kind, a, s, x) { const e = { t, k: this.tick++, kind, a, s, x }; let i = this.events.length; while (i && (this.events[i - 1].t > t)) i--; this.events.splice(i, 0, e); return e; }
  ask(a, s = this.policy.pick(a, this.now)) { this.policy.sent(a, s, this.now); this.servers[s].queue.push(a); a.at = this.now; a.server = s; this.begin(s); return s; }
  begin(s) {
    const v = this.servers[s]; if (v.reading || !v.queue.length) return;
    const a = v.reading = v.queue.shift(); a.cached = Math.min(v.has(a.prompt) * v.block, a.tokens - 1); a.from = this.now;
    a.until = this.now + (a.tokens - a.cached) / (v.speed / (1 + v.drag * v.writing)); this.add(a.until, "started", a, s);
  }
  to(t) {
    while (this.events.length && this.events[0].t <= t) {
      const e = this.events.shift(), v = this.servers[e.s]; this.now = e.t;
      if (e.kind === "ask") this.ask(e.a);
      else if (e.kind === "started") { v.reading = null; v.writing++; v.keep(e.a.prompt); e.a.wait = this.now - e.a.at; this.done.push(e.a); this.policy.started(e.a, e.s, this.now, e.a.cached); this.add(this.now + e.a.reply / v.write, "finished", e.a, e.s); this.begin(e.s); }
      else { v.writing--; this.policy.finished(e.a, e.s, this.now); }
    }
    this.now = Math.max(this.now, t);
  }
}
