import asyncio
import copy

import numpy as np
import pytest
from aiohttp import ClientSession, web

from switchboard.beliefs import Belief
from switchboard.policies import POLICIES, Ask, Switchboard
from switchboard.pretend import Pretend
from switchboard.service import Router, blocks, cached_tokens
from switchboard.sim import Server, run


def ask(i, t, prompt, tokens=None, reply=10):
    return Ask(i, t, tuple(prompt), tokens or len(prompt) * 512, reply)


def test_every_request_is_answered_once_whatever_the_policy():
    rng = np.random.default_rng(0)
    asks = [ask(i, i * 0.05, [int(x) for x in np.cumsum(rng.integers(1, 3, 12))]) for i in range(300)]
    for name, make in POLICIES.items():
        p = make(4)
        r = run(asks, p, [Server(room=100) for _ in range(4)])
        assert len(r["wait"]) == 300 and (r["wait"] > 0).all(), name
        assert p.waiting == [0] * 4 and p.running == [0] * 4, name


def test_it_goes_back_to_the_server_that_remembers():
    p = Switchboard(3)
    a = ask(0, 0, range(20))
    s = p.pick(a, 0)
    p.sent(a, s, 0)
    p.started(a, s, 1, 0, 1)
    p.finished(a, s, 2)
    assert p.pick(ask(1, 3, [*range(20), 99]), 3) == s


def test_but_not_if_the_queue_there_is_too_long():
    p = Switchboard(2)
    a = ask(0, 0, range(4))
    p.sent(a, 0, 0)
    p.started(a, 0, 1, 0, 1)
    p.sent(ask(1, 1, range(100, 180)), 0, 1)  # something huge is now queued on server 0
    assert p.pick(ask(2, 1, range(4)), 1) == 1


def test_it_learns_how_much_a_server_can_hold():
    asks = [ask(i, i * 2.0, range((i % 30) * 1000, (i % 30) * 1000 + 20)) for i in range(600)]
    p = Switchboard(1, room=4000)
    server = Server(room=100)
    r = run(asks, p, [server])
    assert r["skipped"].sum() == 0  # it can never hold 30 prompts at once
    assert p.beliefs[0].room < 600  # and the router stopped expecting it to


def test_it_learns_which_server_is_slow():
    rng = np.random.default_rng(1)
    asks = [ask(i, i * 0.45, [int(x) for x in rng.integers(0, 10**9, 10)]) for i in range(500)]
    p = Switchboard(2)
    r = run(asks, p, [Server(speed=2000), Server(speed=10_000)])
    assert p.speed[1] > 2 * p.speed[0]
    assert (r["where"][100:] == 1).mean() > 0.7


def test_belief_drops_the_oldest_and_keeps_the_start_of_a_prompt():
    b = Belief(5)
    b.sent([1, 2, 3, 4])
    b.sent([10, 11, 12])
    assert b.remembers([1, 2, 3, 4]) == 2
    assert b.remembers([10, 11, 12]) == 3


def test_fingerprints_match_only_as_far_as_the_text_does():
    chat = [{"role": "system", "content": "You help. " * 200}, {"role": "user", "content": "Hello there"}]
    more = [*copy.deepcopy(chat), {"role": "assistant", "content": "Hi " * 200}]
    a, b = blocks({"messages": chat})[0], blocks({"messages": more})[0]
    assert len(b) > len(a) > 3 and b[: len(a)] == a
    chat[0]["content"] = "X" + chat[0]["content"]
    assert blocks({"messages": chat})[0][0] != a[0]
    assert blocks({"model": "other", "messages": more})[0][0] != a[0]


def test_reads_the_remembered_count_from_each_kind_of_server():
    assert cached_tokens({"timings": {"cache_n": 100, "prompt_n": 20}}) == (100, 120)
    assert cached_tokens({"usage": {"prompt_tokens": 50, "prompt_tokens_details": {"cached_tokens": 32}}}) == (32, 50)
    assert cached_tokens({"usage": {"prompt_tokens": 50}}) == (None, 50)


class Rig:
    """Real servers on real ports."""

    def __init__(self, n=3, policy="Switchboard", **k):
        self.fakes, self.policy, self.runners = [Pretend(**k) for _ in range(n)], policy, []

    async def serve(self, app, port=0):
        r = web.AppRunner(app)
        await r.setup()
        site = web.TCPSite(r, "127.0.0.1", port)
        await site.start()
        self.runners.append(r)
        return site._server.sockets[0].getsockname()[1]

    async def __aenter__(self):
        ports = [await self.serve(f.app()) for f in self.fakes]
        self.router = Router([f"http://127.0.0.1:{p}" for p in ports], self.policy)
        self.url = f"http://127.0.0.1:{await self.serve(self.router.app())}"
        self.http = ClientSession()
        return self

    async def __aexit__(self, *_):
        await self.http.close()
        for r in reversed(self.runners):
            await r.cleanup()

    async def say(self, text, stream=False, system="Be brief. " * 300):
        body = {"model": "m", "stream": stream, "messages": [{"role": "system", "content": system}, {"role": "user", "content": text}]}
        async with self.http.post(self.url + "/v1/chat/completions", json=body) as r:
            return r.status, r.headers.get("X-Server"), await r.text()


@pytest.mark.asyncio
@pytest.mark.parametrize("stream", [False, True])
async def test_same_text_goes_to_the_same_server_and_the_reply_is_untouched(stream):
    async with Rig() as g:
        got = [await g.say(f"question {i}", stream) for i in range(6)]
        assert {x[0] for x in got} == {200} and len({x[1] for x in got}) == 1
        assert ("[DONE]" in got[0][2]) == stream
        log = list(g.router.log)
        assert log[0]["cached"] == 0 and log[-1]["cached"] > 500
        assert g.router.policy.waiting == [0] * 3 and g.router.policy.running == [0] * 3


def test_a_server_that_counts_differently_isnt_mistaken_for_a_forgetful_one():
    """On a real Mac, small counting differences convinced the router that each server could hold one chat."""
    from switchboard.onechip import replay

    assert min(replay(Switchboard(3), 102)["room"]) > 150
    assert min(replay(Switchboard(3), 102, slack=0)["room"]) > 150


def test_a_server_that_overwrites_old_chats_isnt_mistaken_for_a_full_one():
    """llama.cpp reuses an old chat's place when a new chat starts with the same instructions."""
    b = Belief(4000)
    for chat in range(1, 60):
        rules, mine = list(range(20)), [chat * 100 + i for i in range(6)]
        b.sent(rules + mine)
        b.read(rules + mine)
        b.sent(rules + [chat * 100 + 50 + i for i in range(6)])
        b.read(rules + [chat * 100 + 50 + i for i in range(6)])
        b.told(b.ages(rules + mine), 20)  # the instructions are still there, and the rest of this chat isn't
    assert b.room >= 4000


def test_a_full_server_is_noticed_and_its_size_is_about_right():
    p, server = Switchboard(1), Server(room=100)
    rng = np.random.default_rng(3)
    run([ask(i, i * 2.0, range(c * 1000, c * 1000 + 10)) for i, c in enumerate(rng.integers(0, 30, 600))], p, [server])
    assert 80 <= p.beliefs[0].room <= 110


def test_a_wrong_guess_is_put_right_when_old_text_turns_out_to_be_there():
    b = Belief(30)
    for i in range(10):
        b.sent(range(i * 100, i * 100 + 10))
        b.read(range(i * 100, i * 100 + 10))
    assert b.remembers(range(10)) == 0
    b.told(b.ages(range(10)), 10)
    assert b.room >= 100 and b.remembers(range(10)) == 10


def test_every_server_gets_a_turn_even_when_the_first_is_faster_than_expected():
    """The first server used to look faster than the untried ones, so it got nearly all the work."""
    rng = np.random.default_rng(2)
    asks = [ask(i, i * 0.5, [int(x) for x in rng.integers(0, 10**9, 10)]) for i in range(300)]
    r = run(asks, Switchboard(3), [Server(speed=50_000) for _ in range(3)])
    assert np.bincount(r["where"], minlength=3).min() > 60


@pytest.mark.asyncio
async def test_a_dead_server_is_skipped_and_nobody_notices():
    async with Rig() as g:
        first = int((await g.say("hello"))[1])
        await g.runners[first].cleanup()
        got = await asyncio.gather(*[g.say(f"q{i}") for i in range(12)])
        assert {x[0] for x in got} == {200}
        assert g.router.up[first] is False and str(first) not in {x[1] for x in got}
        assert g.router.policy.waiting == [0] * 3


@pytest.mark.asyncio
async def test_a_broken_server_is_retried_elsewhere_then_comes_back():
    async with Rig() as g:
        first = int((await g.say("hello"))[1])
        g.fakes[first].fail = 500
        assert (await g.say("again"))[0] == 200
        assert not g.router.up[first]
        g.fakes[first].fail = 0
        await asyncio.sleep(1.3)
        assert g.router.up[first]


@pytest.mark.asyncio
async def test_all_servers_down_says_so():
    async with Rig(2) as g:
        for f in g.fakes:
            f.fail = 500
        status, _, text = await g.say("hi")
        assert status == 503 or "broken" in text


@pytest.mark.asyncio
async def test_bad_requests_get_a_clear_answer():
    async with Rig(1) as g, g.http.post(g.url + "/v1/chat/completions", data="not json") as r:
        assert r.status == 400


@pytest.mark.asyncio
async def test_someone_hanging_up_leaves_nothing_behind():
    async with Rig(1, speed=500) as g:
        t = asyncio.create_task(g.say("slow"))
        await asyncio.sleep(0.2)
        t.cancel()
        await asyncio.sleep(3)
        assert g.router.policy.waiting == [0] and g.router.policy.running == [0]
        assert not g.router.policy.queue[0]


def test_the_report_applies_the_rule():
    from switchboard.bench import PACES, WAYS, summary

    def rows(slow):
        return [{"way": w, "pace": p, "seed": k, "waits": [0.1] * 8 + [slow[w]] * 2, "errors": 0, "read": 10, "tokens": 100} for w in WAYS for p in PACES for k in (1, 2)]

    good = summary(rows({"least busy": 1.0, "cache first": 0.4, "Switchboard": 0.4}))
    assert good.count("PASS") == 4 and "| 0.40, 0.40 |" in good
    assert summary(rows({"least busy": 1.0, "cache first": 0.4, "Switchboard": 0.6})).count("FAIL") == 1
