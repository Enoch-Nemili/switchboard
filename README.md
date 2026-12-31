# Switchboard

A router that sends each AI request to the server that will answer soonest.

**[Run the exchange yourself](https://enoch-nemili.github.io/switchboard/)** and try to beat it. The same router runs in your browser, in JavaScript.

## Why it matters

An AI server has to read your whole message before it answers. In a long chat, most of that message is the same as last time. If the server still remembers it, it can skip that part and answer sooner.

With several servers there's a catch. The one that remembers your chat may have a long queue, and most servers never say what they've forgotten. Switchboard makes a good guess at both.

## Results on real traffic

I replayed two public one-hour logs from the Kimi chatbot (35,639 requests, with the words removed) through simulated servers. Settings were chosen on a made-up log and the first 10 minutes of each real one. I wrote the pass rule, then tested on the other 49 minutes.

How long the unluckiest 1 in 10 waited, at least, for a reply to start, with 8 servers:

| | People chatting | AI agents working |
|---|---|---|
| Taking turns | 9.4 s | 8.9 s |
| Fewest people waiting | 8.6 s | 6.1 s |
| Usual memory-aware recipe, tuned | 6.5 s | 4.5 s |
| Least reading waiting, ignoring memory | 4.4 s | 3.0 s |
| **Switchboard** | **4.1 s** | **2.7 s** |
| If servers told us everything | 4.1 s | 2.8 s |

It passed all four rules. It also came out ahead of the best simple method in six other situations, such as slow servers, less memory and a restart.

**The useful surprise:** most of the gain comes from counting how much *reading* is waiting at each server, not how many *people*. Remembering text takes off another 7 to 11%, and 17 to 25% when servers have four times the memory.

## Results on a real laptop

Three real AI servers (llama.cpp, Qwen2.5 1.5B) on a MacBook Pro M5, 24 runs, 2,544 replies. All three share one chip, so moving work around can't help much. A tie with the usual recipe is the best to hope for.

| Slowest 1 in 10 waited at least | Calm | Busy |
|---|---|---|
| Fewest people waiting | 0.36 s | 1.59 s |
| Usual memory-aware recipe | 0.27 s | 1.11 s |
| **Switchboard** | **0.28 s** | **1.20 s** |

**It passed three of the four rules I set beforehand.** Nothing broke, it kept up with the usual recipe, and it stopped underestimating what servers remember. It missed the fourth: waits had to be 30% shorter than ignoring memory, and they were 24% shorter at both paces.

This is the third run, with version 0.2. In [the second](results/mac-2/RESULTS.md), version 0.1 was 26% and 33% shorter. Four rounds a run isn't enough to tell those apart, so I don't read anything into it.

### What the first laptop run taught me

The first version lost. Its slowest waits were twice as long as the usual recipe's ([results](results/mac-1/RESULTS.md)). Two bugs, both invisible in my simulation:

1. **It mistook a different way of counting for forgetting.** Servers report what they remembered in tokens, and the router works in blocks of 256 characters. The conversion often came out slightly low. Each time, the router lowered its guess of that server's memory, until it thought each could hold about one chat.
2. **It mistook "still reading" for "forgot"** when two similar chats arrived together.

My tests missed the first because I'd written pretend servers that counted exactly the way the router does. Now they count differently on purpose.

### What version 0.2 fixed

I ran the real llama.cpp server with very little memory and a tiny stand-in model, and found two more:

1. **It thought servers were full when they weren't.** When a new chat starts with the same instructions as an old one, llama.cpp writes over the rest of the old one. The router took that as running out of room. On the laptop, 18 of its 24 guesses were far too low. Now it's none of 24. In the small-memory test, servers had to reread 15 to 19% of the text, down from 33 to 51%.
2. **It could send nearly everything to one server.** The first server to beat the starting guess for speed looked faster than the untried ones, so it kept getting the work.

I've now replayed the traffic logs three times, once after each set of fixes, so they're no longer a completely fresh test. The tables show the latest replay.

## How it works

For each request, Switchboard estimates the wait at every server:

> (reading already waiting there + the part of this message it would have to read) ÷ how fast it reads

- **What each server remembers** is a guess ([`beliefs.py`](switchboard/beliefs.py)), corrected each time a reply says how much was really remembered.
- **How fast it reads** is learned from how long replies take to start.
- **If a server stops answering,** its waiting requests move to another. It's used again once it recovers ([`service.py`](switchboard/service.py)).

It speaks the OpenAI format, so existing apps only need a new address.

## Run it

```bash
pip install -e .
switchboard serve http://localhost:8001 http://localhost:8002   # in front of your own servers
bash run.sh check                                               # try it with three small AI servers on a Mac
python -m switchboard.final                                     # the real-traffic test, about 30 seconds
```

If several servers share one chip, add `--sharing 3` with the number that share it.

## Limits

- **This isn't a new idea.** [llm-d](https://github.com/llm-d/llm-d), [NVIDIA Dynamo](https://github.com/ai-dynamo/dynamo) and the [vLLM router](https://github.com/vllm-project/production-stack) also send requests to servers that remember them. I built this to understand the problem, and to see how far a router gets when servers tell it nothing.
- **"Usual recipe" is my own version** of the common approach, tuned over 48 settings. It isn't a test of anyone's product.
- **The big result uses simulated servers.** They read one message at a time. Many real ones read several together, which would shrink some gaps.
- **It can now guess too high.** On a llama.cpp server that really is full, it may take a while to notice. In my small-memory test that cost nothing measurable against the usual recipe.

## Checks

The tests cover servers that die, break, recover, count differently or have callers hang up. [`parity.mjs`](tests/parity.mjs) checks that the website's JavaScript sends requests to the same places as the Python.

MIT licence. The traffic logs in `data/` come from [Mooncake](https://github.com/kvcache-ai/Mooncake) (FAST '25), under the Apache 2.0 licence.
