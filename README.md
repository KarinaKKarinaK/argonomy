# Argonomy

Our entry for the Hebbian x Gemini Robotics and Physical AI Hackathon 2026 (Singapore, 29 November 2026).

Argonomy adds three things to a robot agent built on [Hebbian RUA](https://github.com/Hebbian-Robotics/rua): memory between runs, steering while it moves, and follow-up requests. You talk to the robot, and it gets better at the job.

RUA's example viewer says these are out of its scope: "Multi-turn user prompting, steering an active run with additional instructions, and memory between runs". We built them into that viewer and its agent loop.

## What it does
| Addition | How it works |
|----------|--------------|
| Memory between runs | When the agent finishes, it can report up to five lessons. They are kept in `lessons.json` beside the run history and shown at the top of every observation in later runs. Each lesson can be switched off. You can add your own advice. |
| Steering in flight | A message to an active run stops the arm, discards the command the model was about to run, and shows the model the message. Saying or typing "stop" takes RUA's existing stop path. |
| Follow-up | A message after a run starts a new run that is told the earlier task and how it ended. |
| Voice | A hold-to-talk button turns speech into text in the browser. It goes down the same path as typing. |
| Growing with the user | Each lesson keeps a track record: the runs it was part of and how many completed. Corrections you make mid-run are turned into lessons. It all lives in a plain file you own. |
| Measuring it | One switch runs a task with no lessons. Each run records turns, time, lessons used and messages, and the panel shows the last runs side by side. |

Why this should make runs faster and more accurate with no training, what to measure, and the demo tasks: [docs/WHY.md](docs/WHY.md).

## Run it
Needs git, Node 22.22 or newer, pnpm and [uv](https://docs.astral.sh/uv/).

```sh
scripts/setup_rua.sh
```
This clones RUA v0.1.11 into `rua-checkout/`, applies `rua/argonomy.patch`, and builds the viewer. It then prints the two commands to start the station and the viewer. Open http://127.0.0.1:8793/viewer/ and scroll the right panel to "Talk to the robot".

Our follower arm's calibration is in `arm-configs/`. How it was set up, and how to fix an arm whose motors all answer as number 1, is in [docs/ARM.md](docs/ARM.md).

A model key (Gemini) goes into the viewer's Settings. Setting up a real arm and cameras is covered by Hebbian's [getting-started guide](https://github.com/Hebbian-Robotics/rua/blob/v0.1.11/docs/getting-started.md).

If `pnpm install` fails with "Failed to switch pnpm", the pinned pnpm did not finish installing itself. Run `node install.js` inside `~/Library/pnpm/.tools/pnpm/12.16.1/node_modules/pnpm` and try again.

## Tests
```sh
cd rua-checkout && pnpm test:viewer
```
Last run on 29 Nov 2026: 219 passed. That is RUA's own 207 tests plus 12 of ours, in `examples/typescript/agent/tests/operator-memory.test.ts` and `examples/typescript/viewer/server/tests/lessons.test.ts`. They use a scripted model and a scripted station. No key, no arm.

## What the patch changes
All paths are under `examples/typescript/` in RUA.

| File | Change |
|------|--------|
| `agent/src/tools.ts` | `finish` takes optional `lessons`. Lessons and the previous run go into the system prompt, sent once. Operator messages go at the top of every observation. New `OperatorChannel`. |
| `agent/src/loop.ts` | An operator message stops the arm and forces a fresh observation. Stale commands are refused. Lessons are returned when the run ends. |
| `agent/src/execution.ts`, `run.ts`, `index.ts` | Carry lessons and the operator channel through |
| `viewer/server/src/lessons.ts` | New. Lessons in memory or in a JSON file, each with a track record of runs and completions. |
| `viewer/server/src/run-manager.ts` | Loads active lessons into a run, stores new ones, `say()` for steering, `followUpOf`, `useLessons`, per-run memory figures |
| `viewer/server/src/server.ts` | `GET` and `POST /api/lessons`, `POST /api/lessons/:id`, `POST /api/runs/:id/messages` |
| `viewer/shared/run-api.ts` | Schemas for the above |
| `viewer/src/features/agent/operator-panel.tsx` | New. Message box, hold to talk, lessons list with switches, a switch for all lessons, runs compared. |
| `viewer/src/features/agent/agent-control.tsx`, `use-agent-run.ts`, `agent-api.ts` | Wire the panel in |

## What is real, what is simulated
| Part | Status on 29 Nov 2026, 12:00 SGT |
|------|-----------------------------------|
| Lessons, steering, follow-up in RUA's agent and viewer server | Real code. Tested with a scripted model and station. |
| Operator panel in the viewer | Real. Opened in a browser, a lesson added from the page. |
| Hold to talk | Written. Not yet tried with a microphone. |
| A run with Gemini | Not yet done |
| A run on a real SO-101 with cameras | Not yet done. So far only RUA's no-physics stand-in arm. |

## Also in this repo
`argonomy/`, `run.py`, `web/` and `tests/test_argonomy.py` are an earlier Python prototype of the same behaviour on a fake table. Run `python3 tests/test_argonomy.py` and `python3 run.py`. It is kept as a reference and is not part of the demo.

## Stack
| Piece | Use |
|-------|-----|
| SO-101 arm | The robot |
| Hebbian RUA v0.1.11 | Station, robot tools, viewer and agent loop that we extend |
| Gemini 4 | The model that drives the agent |

## License
MIT. See [LICENSE](LICENSE). RUA is MIT licensed by Hebbian Robotics.
