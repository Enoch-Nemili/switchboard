from __future__ import annotations

import asyncio
from pathlib import Path

import click

HERE = Path(__file__).resolve().parent.parent
MODEL = "Qwen/Qwen2.5-1.5B-Instruct-GGUF:Q4_K_M"


@click.group()
def main() -> None:
    """Sends each AI request to the server that already remembers most of it."""


@main.command()
@click.argument("servers", nargs=-1, required=True)
@click.option("--port", default=8460)
@click.option("--policy", default="Switchboard")
@click.option("--sharing", default=1, help="How many of these servers share each chip.")
def serve(servers: tuple[str, ...], port: int, policy: str, sharing: int) -> None:
    """Runs the router in front of SERVERS, such as http://localhost:8001 http://localhost:8002"""
    from aiohttp import web

    from .service import Router

    web.run_app(Router(list(servers), policy, sharing=sharing).app(), host="127.0.0.1", port=port)


@main.command()
@click.option("--model", default=MODEL)
@click.option("--rounds", default=4)
@click.option("--quick", is_flag=True, help="A few chats, to see that it works.")
@click.option("--pretend", is_flag=True, help="Pretend servers, no AI model needed.")
def bench(model: str, rounds: int, quick: bool, pretend: bool) -> None:
    """Compares ways of routing on real AI servers on this machine."""
    from . import bench as b

    where = HERE / ("results/check" if quick or pretend else "results/mac-2")
    runs = asyncio.run(b.bench(None if pretend else model, where, 1 if quick else rounds, **({"n": 6, "turns": 3} if quick else {})))
    text = b.summary(runs)
    (where / "RESULTS.md").write_text(text + "\n")
    click.echo("\n== Results\n" + text)
