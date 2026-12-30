"""The final test, on 49 minutes of real traffic that no setting was chosen on.

Practice was the synthetic log and the first 10 minutes of each real one. The rule below was written
before this was run.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

from .policies import POLICIES
from .sim import Server, load, run, score

RULE = [
    ("Beats the usual cache-aware recipe", "p90 wait at least 20% shorter, on both logs, with 8 servers"),
    ("Remembering matters", "p90 wait shorter than the version with no memory, on both logs, with 8 servers"),
    ("Close to knowing everything", "p90 wait within 10% of the all-seeing version, on both logs, with 8 servers"),
    ("No bad surprises", "never more than 5% worse at p90 than the best simple method, in any situation tested"),
]
HELD = (600, 3600)
SIMPLE = ("take turns", "least busy", "sticky", "cache first", "least work")

SITUATIONS: dict[str, tuple[int, Callable[[int], list[Server]], bool]] = {
    "8 servers": (8, lambda n: [Server() for _ in range(n)], False),
    "6 servers, very busy": (6, lambda n: [Server() for _ in range(n)], False),
    "12 servers, quiet": (12, lambda n: [Server() for _ in range(n)], False),
    "half the memory": (8, lambda n: [Server(room=400) for _ in range(n)], False),
    "four times the memory": (8, lambda n: [Server(room=3200) for _ in range(n)], False),
    "two slow servers": (8, lambda n: [Server(speed=8000 if i > 1 else 3000) for i in range(n)], False),
    "one restarts halfway": (8, lambda n: [Server() for _ in range(n)], True),
}


def test(data: Path) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for log, file in (("chat", "conversation_trace.jsonl"), ("agents", "toolagent_trace.jsonl")):
        asks = load(data / file, *HELD)
        out[log] = {"requests": len(asks)}
        for name, (n, make, crash) in SITUATIONS.items():
            out[log][name] = {k: score(run(asks, P(n), make(n), (2100, 0) if crash else None)) for k, P in POLICIES.items()}
    return out


def verdict(r: dict[str, Any]) -> list[tuple[str, bool, str]]:
    p = {log: {k: v["p90"] for k, v in r[log]["8 servers"].items()} for log in ("chat", "agents")}
    gain = [1 - p[x]["Switchboard"] / p[x]["cache first"] for x in p]
    memory = [1 - p[x]["Switchboard"] / p[x]["least work"] for x in p]
    ceiling = [p[x]["Switchboard"] / p[x]["all-seeing"] - 1 for x in p]
    worst = max((r[x][s]["Switchboard"]["p90"] / min(r[x][s][k]["p90"] for k in SIMPLE) - 1, f"{x}, {s}") for x in p for s in SITUATIONS)
    said = lambda v: " and ".join(f"{100 * x:+.0f}%" for x in v)  # noqa: E731
    return [
        (RULE[0][0], min(gain) >= 0.2, f"{said(gain)} shorter"),
        (RULE[1][0], min(memory) > 0, f"{said(memory)} shorter"),
        (RULE[2][0], max(ceiling) <= 0.1, f"{said(ceiling)} longer than the ceiling"),
        (RULE[3][0], worst[0] <= 0.05, f"worst case {100 * worst[0]:+.0f}% ({worst[1]})"),
    ]


if __name__ == "__main__":
    here = Path(__file__).resolve().parent.parent
    res = test(here / "data")
    (here / "results").mkdir(exist_ok=True)
    (here / "results/sim.json").write_text(json.dumps(res, indent=1))
    for log in ("chat", "agents"):
        for s in SITUATIONS:
            print(f"\n{log}, {s}")
            for k, v in res[log][s].items():
                print(f"  {k:12} half {v['half']:6.2f}s  p90 {v['p90']:6.2f}s  p99 {v['p99']:6.2f}s  under 2s {100 * v['on_time']:3.0f}%  skipped {100 * v['skipped']:3.0f}%")
    print()
    for name, ok, why in verdict(res):
        print("PASS" if ok else "FAIL", name, "|", why)
