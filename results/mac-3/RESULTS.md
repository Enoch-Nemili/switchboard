**Calm: a new chat about every 2.0 seconds**

| | Usual wait for the first word | Slowest 1 in 10 | Each round | Prompt text it had to read |
|---|---|---|---|---|
| least busy | 0.12 s | 0.36 s | 0.36, 0.34, 0.42, 0.26 | 21% |
| cache first | 0.07 s | 0.27 s | 0.19, 0.17, 0.41, 0.21 | 12% |
| Switchboard | 0.07 s | 0.28 s | 0.21, 0.20, 0.42, 0.18 | 12% |

**Busy: a new chat about every 0.6 seconds**

| | Usual wait for the first word | Slowest 1 in 10 | Each round | Prompt text it had to read |
|---|---|---|---|---|
| least busy | 0.30 s | 1.59 s | 2.29, 1.30, 1.29, 1.47 | 26% |
| cache first | 0.17 s | 1.11 s | 1.15, 1.41, 0.94, 0.99 | 16% |
| Switchboard | 0.16 s | 1.20 s | 2.00, 0.98, 1.14, 0.89 | 15% |

- PASS: Nothing breaks (0 failed)
- FAIL: Much better than ignoring memory (shorter by +24% calm, +24% busy)
- PASS: Keeps up with the usual recipe (longer by +3% calm, +8% busy)
- PASS: No false alarms about memory (0 of 24)
