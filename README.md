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

## Loops workbench
`loops/` is a workbench for comparing agent loops on the same arm. It runs beside the Argonomy viewer.

| Part | What it is |
|------|-----------|
| `loops/loops.sh` | One command for everything: `station`, `sim`, `viewer [stock|argonomy|all]`, `ui`, `run <loop> "task"`, `status`, `stop` |
| `loops/loops_ui.py`, `loops_studio.html` | The studio on http://127.0.0.1:8790/. Settings, camera and arm, and a prompt box. Its `/viewer/` page is RUA's viewer with a switch between the stock viewer and the Argonomy one. |
| `loops/rua_eval/` | Agent architectures in Python (`react`, `harness`, `amp`, `embo` and others), run on the same RUA tools and the same budget. On simulated tasks it scores from the simulator's physics, not from the agent's own report. |
| `loops/setup.sh` | Builds both viewers, syncs `rua_eval`, creates `loops/.env` |

```sh
cd loops && ./setup.sh                 # then put GEMINI_API_KEY in loops/.env, never commit it
./loops.sh station && ./loops.sh viewer all && ./loops.sh ui
./loops.sh run harness "Describe what you can observe. Keep the arm still."
SIM=1 ./loops.sh run react "task"      # dry run on RUA's no-physics stand-in arm
cd rua_eval && uv run pytest           # its own tests, with a fake model
```
Ports: station 8792, stand-in arm 8892, stock viewer 8793, Argonomy viewer 8794, studio 8790. Do not run a `loops.sh run` while a viewer run is active: both would drive the arm.

`loops.sh station` was written for a 12 V arm from Hebbian's registry. For our own 7.4 V follower arm, start the station with `scripts/station_7v4.sh` first, then use the rest of `loops.sh` as usual. See [docs/ARM.md](docs/ARM.md).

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
| Part | Status on 29 Nov 2026, 13:50 SGT |
|------|-----------------------------------|
| Lessons, steering, follow-up in RUA's agent and viewer server | Real code. Tested with a scripted model and station. |
| Operator panel in the viewer | Real. Opened in a browser, a lesson added from the page. |
| Hold to talk | Written. Not yet tried with a microphone. |
| A run with Gemini | Not yet done |
| Our follower arm (serial 5C93149043) | Motors numbered, calibrated, and recognised by a RUA station: arm `disabled`, no fault, readings match the calibration pose (29 Nov, 13:42). No powered run yet. |
| A run on a real SO-101 with cameras, in the Argonomy viewer | Not yet done |
| Loops workbench | Merged from the `loops-studio` branch at 13:50. Not re-run by us after the merge, apart from the RUA patch it carries. |

## Also in this repo
`setup/rua_hackathon_skill/` is Hebbian's hackathon setup guide, kept for reference.

`argonomy/`, `run.py`, `web/` and `tests/test_argonomy.py` are an earlier Python prototype of the same behaviour on a fake table. Run `python3 tests/test_argonomy.py` and `python3 run.py`. It is kept as a reference and is not part of the demo.

## Stack
| Piece | Use |
|-------|-----|
| SO-101 arm | The robot |
| Hebbian RUA v0.1.11 | Station, robot tools, viewer and agent loop that we extend |
| Gemini 4 | The model that drives the agent |

## License
MIT. See [LICENSE](LICENSE). RUA is MIT licensed by Hebbian Robotics.
