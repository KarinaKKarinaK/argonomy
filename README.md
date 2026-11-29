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

## Before and after
The same RUA viewer, on the same arm, without and with our patch.

<table>
<tr><th>Before: RUA 0.1.11 as shipped</th><th>After: with Argonomy</th></tr>
<tr>
<td valign="top"><img src="docs/img/before-panel.jpg" alt="RUA's task panel as shipped: a task box and the line Each task starts a new run; history is not carried over" width="360"></td>
<td valign="top"><img src="docs/img/after-panel.png" alt="The task panel with Argonomy: Talk to the robot, Hold to talk, Lessons kept between runs with switches, an advice box and Runs compared" width="360"></td>
</tr>
</table>

Both pictures were taken on 29 November 2026 with our own arm connected and its motors off. The two lessons in the right-hand picture were typed in as operator advice for the picture. No agent run had been done yet, which is why "Runs compared" is empty. Full window: [before](docs/img/before-viewer.jpg), [after](docs/img/after-viewer.jpg).

| | Before | After |
|---|--------|-------|
| What a new run knows | Nothing. "Each task starts a new run; history is not carried over." | Every lesson that is switched on, sent once at the start |
| When a run goes wrong | Stop it and start again | Say or type a correction. The arm stops, the stale command is dropped, the run carries on. |
| Asking for the next thing | Type a full new task from scratch | "Now put it back". The new run is told the last task and how it ended. |
| How the operator talks to it | A task box, before the run only | A message box and hold to talk, during and after a run |
| What a finished run leaves behind | A log | Up to five lessons, kept in a file you own |
| Fixing a bad habit | Rewrite the task text by hand each time | Type one line of advice. It stays until you switch it off. |
| Knowing if memory helps | No way to tell | One switch runs with no lessons. Each run records turns, time, lessons used and messages. |
| Trusting a lesson | Not applicable | Each lesson shows the runs it was part of and how many completed |
| Tokens spent on memory | Not applicable | Lessons are sent once per run, not on every turn |

The right-hand column is code that passes tests with a scripted model. What it does with a real model on a real arm is still to be measured: see "What is real, what is simulated".

## From lessons to robot skills
Coding agents have skills: small files, each with a name, a line saying when to use it, and instructions, loaded only when the task calls for one. A robot agent can have the same thing, and the pieces we built are what it needs.

| A skill needs | What we built | What is left to build |
|---------------|---------------|-----------------------|
| Somewhere to keep what was learned, outside the model | `lessons.json`, plain text, owned by the user | Group lessons into one file per job |
| A way to load it into a run | Lessons go into the system prompt at the start | Load only the skill that matches the task |
| A way to write it without a programmer | The agent reports lessons in `finish`. The operator adds advice in one line. | |
| A way to correct it | Messages during a run. Corrections are turned into lessons. | |
| A way to know if it works | A track record per lesson, and the lessons-off comparison | A track record per skill |
| The steps themselves, not only advice | `finish` asks for what worked with its numbers, so a later run can batch its moves | Save the working action sequence as a program. RUA can already compile, export and import one. |
| Sharing | The file can be copied to another machine | Import a skill on another arm. RUA recompiles a saved program on import. |

So a robot skill on RUA would be a folder: a card (name, when to use it), the lessons, and the compiled action sequence that worked. RUA already has the compiler and the import. What it lacks is the part that writes, keeps, corrects and measures them, and that is what this patch adds.

## Run it
Needs git, Node 22.22 or newer, pnpm and [uv](https://docs.astral.sh/uv/).

```sh
scripts/setup_rua.sh
```
This clones RUA v0.1.11 into `rua-checkout/`, applies `rua/argonomy.patch`, and builds the viewer. It then prints the two commands to start the station and the viewer. Open http://127.0.0.1:8793/viewer/ and scroll the right panel to "Talk to the robot".

Our follower arm's calibration is in `arm-configs/`. How it was set up, and how to fix an arm whose motors all answer as number 1, is in [docs/ARM.md](docs/ARM.md).

A model key (Gemini) goes into the viewer's Settings. Setting up a real arm and cameras is covered by Hebbian's [getting-started guide](https://github.com/Hebbian-Robotics/rua/blob/v0.1.11/docs/getting-started.md).

### LiveKit and phone camera in Loops Studio

Set `LIVEKIT_URL`, `LIVEKIT_API_KEY`, and `LIVEKIT_API_SECRET` in the private
`loops/.env` file. Use the project's `wss://...livekit.cloud` URL. The real
station started by `loops/loops.sh station` reads these values and publishes
its wrist camera to LiveKit. It runs with recording disabled, so FFmpeg is not
required. Restart a running station after changing credentials.

Open the studio at `http://127.0.0.1:8790/`. Under **Cameras**, enter a label
such as `overhead` and select **Create invite**. Scan the QR code or copy the
private invite link to your phone, allow camera access, and tap **Start
streaming**. The feed appears as `phone_overhead`. Select it under **Preview and
agent camera** to show its frames and use it in either viewer or `rua_eval`
agent runs. The studio previews LiveKit video over WebRTC and falls back to JPEG
snapshots while connecting. The same camera is available in RUA's viewer under **Workspace**.
If no wrist camera is plugged in, the station can still start for phone video;
set `WRIST_CAMERA=none` to skip USB camera discovery entirely.

Without the arm, run `loops/loops.sh sim` to start RUA's no-hardware stand-in
with LiveKit, then open the studio and create the phone invite. The studio
uses the stand-in for the invite and camera preview while the real station is
down. For an agent run, choose a `rua_eval` loop and **Stand-in**. A phone invite
belongs to the station room that issued it, so create a new invite when you
switch to the real arm.

For a faster phone stream, use the [public phone camera page](https://quanghpv.github.io/loops-phone-camera/).
Its source is in [QuangHPV/loops-phone-camera](https://github.com/QuangHPV/loops-phone-camera),
with a copy under `docs/phone-camera/` in this repo. It targets 30 fps at
640 × 480 by default and sends the camera track directly, without a canvas copy.
Set `HEBBIAN_PHONE_PAGE_URL` to that URL in the private `loops/.env`, restart
the RUA station or stand-in, and create a new invite. The station generates
the QR code for the selected page. The phone page shows actual sent fps and
network round trip time. It uses no microphone. Keep the invite private: its
URL fragment contains a one-hour LiveKit publishing token.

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
| Our follower arm (serial 5C93149043) | Motors numbered, calibrated, and recognised by a RUA station. It cannot be enabled yet: the base motor runs away when switched on, and RUA correctly refuses. See docs/ARM.md. |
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

## Next steps
Where to take it after the hackathon. None of this is built yet.

- Group lessons into named skills, one per job, loaded only when relevant.
- Save the working action sequence as a program, which RUA can already compile and move between arms.
- Send the patch to Hebbian as a pull request.

## License
MIT. See [LICENSE](LICENSE). RUA is MIT licensed by Hebbian Robotics.
