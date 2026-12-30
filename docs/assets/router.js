/* Switchboard's logic in JavaScript, with the same pretend servers as switchboard/sim.py.
   tests/parity.mjs checks that both languages send every request to the same place. */
export const BLOCK = 512;

export class Belief {
  constructor(room) { this.blocks = new Map(); this.room = room; } // oldest first; true once the server has read it
  remembers(p) { let n = 0; for (const b of p) { if (!this.blocks.has(b)) break; n++; } return n; }
  surelyRead(p) { let n = 0; for (const b of p) { if (!this.blocks.get(b)) break; n++; } return n; }
  sent(p) { for (let i = p.length - 1; i >= 0; i--) { const was = this.blocks.get(p[i]) || false; this.blocks.delete(p[i]); this.blocks.set(p[i], was); } this.trim(); }
  read(p) { for (const b of p) if (this.blocks.has(b)) this.blocks.set(b, true); }
  trim() { for (const k of this.blocks.keys()) { if (this.blocks.size <= this.room) break; this.blocks.delete(k); } }
  told(thought, sure, actual, held) {
    if (actual < sure) { this.room = Math.max(16, Math.min(this.room, 0.97 * held)); this.trim(); }
    else if (actual > thought) this.room *= 1.25;
    else this.room *= 1.002;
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
    super(n); this.beliefs = Array.from({ length: n }, () => new Belief(room)); this.speed = Array(n).fill(speed);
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
    this.expected.set(a.id, [got, b.surelyRead(a.prompt), b.blocks.size, now]); this.queue[s].set(a.id, Math.max(1, a.tokens - got * this.block)); b.sent(a.prompt);
  }
  started(a, s, now, cached) {
    super.started(a, s); this.queue[s].delete(a.id); const [thought, sure, held, when] = this.expected.get(a.id); this.expected.delete(a.id); this.beliefs[s].read(a.prompt);
    const read = a.tokens - cached, took = now - Math.max(when, this.free[s]);
    if (read > this.learnFrom && took > 0.01) this.speed[s] += 0.05 * (read / took - this.speed[s]);
    this.free[s] = now; this.beliefs[s].told(thought, sure, Math.floor(cached / this.block), held);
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
