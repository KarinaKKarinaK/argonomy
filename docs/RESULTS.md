# Results

Back to the [README](../README.md).

## What changed, in numbers
| | RUA 0.1.11 example viewer | With Argonomy |
|---|---|---|
| Lessons kept after a run | 0 | Up to 5 per run, at most 8 given to the next run |
| Model turns on a repeated simple task | 3.0 | 2.0 |
| Seconds on that task | 27.1 | 17.1 (37% less) |
| Input tokens on that task | 16,965 | 9,916 (42% fewer) |
| Ways to redirect a moving arm | Stop | Stop, or a message that changes the plan |
| What a new run knows of the last one | Nothing | Its task and how it ended |
| Lessons kept from 28 benchmark runs | n/a | 5, after near-duplicates are dropped |
| Tests | 207 | 230 (RUA's 207 still pass) |
| Teleoperation or training needed | None | None |

The run figures are from the benchmark in the benchmark below, on RUA's simulated arm.

## Benchmark
Measured on 29 November 2026, 15:05 to 15:38 SGT, through the patched viewer with `gemini-4-neon` at low reasoning effort. The arm was **RUA's no-physics stand-in with no camera**, so these show the software path working with a real model. They say nothing yet about a physical arm.

**39 runs, 39 completed.** 28 of them were a benchmark of two tasks, alternating lessons off and on, starting with no lessons kept.

| Task | Lessons | Runs | Completed | Avg turns | Avg seconds | Avg input tokens | Avg output tokens |
|------|---------|------|-----------|-----------|-------------|------------------|-------------------|
| Raise the gripper 50 mm, lower it back | With | 7 | 7 | 2.0 | 17.1 | 9,916 | 573 |
| | Without | 9 | 9 | 3.0 | 27.1 | 16,965 | 1,170 |
| Trace a 40 mm square, open and close the gripper | With | 6 | 6 | 3.0 | 41.5 | 19,342 | 1,301 |
| | Without | 6 | 6 | 3.2 | 42.3 | 21,751 | 2,043 |
| Both tasks | With | 13 | 13 | 2.5 | 28.4 | 14,267 | 909 |
| | Without | 15 | 15 | 3.1 | 33.2 | 18,879 | 1,519 |

What this says, and what it does not:
- On the simple task lessons took a third off the turns (3.0 to 2.0), 37% off the time and 42% off the input tokens. Every run with lessons took 2 turns and every run without took 3.
- On the longer task lessons barely changed turns or time (41.5 s against 42.3 s). They cut output tokens by about a third. Most of that run is arm motion, which lessons do not shorten.
- Completion was 100% both ways, so on this stand-in these runs show nothing about success rate.
- The groups are small. One "with" run in the first task had no lessons to use yet, so it counts as "without".

| Check | What happened |
|-------|---------------|
| Advice reaches the model | Advice: "Always begin your final answer with the word READY." With lessons on, the reply began "READY." With lessons off, it did not. |
| The agent writes useful lessons | After its first motion run it wrote: "Execute both the raise to [391.4, 0, 276.5] mm and the return to [391.4, 0, 226.5] mm in a single two-step action_sequence". The next run did exactly that. |
| Steering | During a five-repeat task we sent "Change of plan: stop the raising and lowering. Open the gripper fully instead, then finish." Reply: "Followed the operator's updated instruction". Gripper read 1.0 afterwards. |
| Follow-up | Then "Now close it again." with no other context. Reply: "Closed the gripper". Gripper read 0.0. |
| Near-duplicate lessons | Before the fix, 6 runs left 8 agent lessons that said nearly the same. After it, 28 runs left 5. |

Estimated model cost for all 39 runs: about 1.75 US dollars, from the token counts at the rates the viewer's own estimate implies.

Reproduce the table from your own runs:
```sh
python3 scripts/compare_runs.py rua-checkout/.agent-runs --task "Raise the gripper"
```
