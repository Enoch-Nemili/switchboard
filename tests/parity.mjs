// Checks that the website's JavaScript router makes the same choices as the Python one. Run: node tests/parity.mjs
import { readFileSync } from "node:fs";
import { CacheFirst, Exchange, Server, Switchboard, TakeTurns } from "../docs/assets/router.js";
const { cases } = JSON.parse(readFileSync(new URL("parity.json", import.meta.url))), make = { "take turns": n => new TakeTurns(n), "cache first": n => new CacheFirst(n), Switchboard: n => new Switchboard(n) };
let bad = 0;
for (const want of cases) for (const [name, { where, wait }] of Object.entries(want.answers)) {
  const x = new Exchange(make[name](want.servers), Array.from({ length: want.servers }, (_, i) => new Server({ speed: want.speed[i], room: want.room })));
  const asks = want.asks.map(([t, prompt, tokens, reply], id) => ({ id, t, prompt, tokens, reply }));
  asks.forEach(a => x.add(a.t, "ask", a, 0)); x.to(1e9);
  const wrong = asks.filter((a, i) => a.server !== where[i] || Math.abs(a.wait - wait[i]) > 1e-6).length; bad += wrong;
  console.log(`${name}, room ${want.room}: ${asks.length} requests, ${wrong} different`);
}
process.exit(bad ? 1 : 0);
