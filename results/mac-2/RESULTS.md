**Calm: a new chat about every 2.0 seconds**

| | Usual wait for the first word | Slowest 1 in 10 | Each round | Prompt text it had to read |
|---|---|---|---|---|
| least busy | 0.12 s | 0.36 s | 0.48, 0.34, 0.41, 0.26 | 22% |
| cache first | 0.07 s | 0.27 s | 0.26, 0.16, 0.41, 0.17 | 12% |
| Switchboard | 0.08 s | 0.27 s | 0.25, 0.17, 0.43, 0.17 | 13% |

**Busy: a new chat about every 0.6 seconds**

| | Usual wait for the first word | Slowest 1 in 10 | Each round | Prompt text it had to read |
|---|---|---|---|---|
| least busy | 0.29 s | 1.48 s | 1.63, 1.14, 1.28, 1.62 | 26% |
| cache first | 0.15 s | 1.06 s | 1.06, 1.42, 0.93, 0.87 | 15% |
| Switchboard | 0.15 s | 0.99 s | 1.26, 0.98, 0.86, 0.78 | 14% |

- PASS: Nothing breaks (0 failed)
- FAIL: Much better than ignoring memory (shorter by +26% calm, +33% busy)
- PASS: Keeps up with the usual recipe (longer by +1% calm, -7% busy)
