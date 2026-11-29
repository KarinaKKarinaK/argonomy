# Argonomy

**Memory, steering and follow-up for robot agents on Hebbian RUA.** You talk to the robot, and it gets better at the job.

Built at the Hebbian x Gemini Robotics and Physical AI Hackathon 2026, Singapore, 29 November 2026. Stack: [Hebbian RUA](https://github.com/Hebbian-Robotics/rua) 0.1.11, Gemini 4, SO-101 arm.

<table>
<tr><th>Before: RUA 0.1.11 as shipped</th><th>After: with Argonomy</th></tr>
<tr>
<td valign="top"><img src="docs/img/before-panel.jpg" alt="RUA's task panel as shipped: a task box and the line Each task starts a new run; history is not carried over" width="360"></td>
<td valign="top"><img src="docs/img/after-panel.png" alt="The task panel with Argonomy: blocks for talking to the robot, lessons kept between runs with a switch beside each, and runs compared" width="360"></td>
</tr>
</table>

Both pictures were taken on 29 November 2026. The left one has our own arm connected with its motors off. The right one is on RUA's stand-in arm and shows the part of the panel below the model pickers. The two lessons were typed in as operator advice for the picture, and no agent run had been done yet. The new blocks use the same element and styles as RUA's own "Run options". Full window: [before](docs/img/before-viewer.jpg), [after](docs/img/after-viewer.jpg).

## Contents
- [The problem](#the-problem)
- [Features](#features)
- [Innovation highlights](#innovation-highlights)
- [How it works](#how-it-works)
- [Constraints and how we worked around them](#constraints-and-how-we-worked-around-them)
- [Numbers](#numbers)
- [Before and after, row by row](#before-and-after-row-by-row)
- [From lessons to robot skills](#from-lessons-to-robot-skills)
- [Run it](#run-it)
- [Loops workbench](#loops-workbench)
- [Tests](#tests)
- [What the patch changes](#what-the-patch-changes)
- [What is real, what is simulated](#what-is-real-what-is-simulated)
- [Repository layout](#repository-layout)
- [Next steps](#next-steps)

## The problem
A robot agent on RUA starts every run from nothing. RUA's example viewer says so in its own README:

> Multi-turn user prompting, steering an active run with additional instructions, and memory between runs are outside the example's scope. [...] Each new run starts with a fresh model conversation.

So the robot repeats yesterday's mistake, a run that is going wrong can only be stopped, and every request has to be typed out from scratch. One of RUA's users opened [issue #89](https://github.com/Hebbian-Robotics/rua/issues/89) asking for memory between runs.

Argonomy adds all three to RUA's own viewer and agent loop, as one patch.

## Features
| | Feature | What you get |
|---|---------|--------------|
| 1 | **Memory between runs** | When the agent finishes, it reports up to five lessons. They are kept in `lessons.json` and given to every later run. |
| 2 | **Steering in flight** | Say or type a correction while the arm moves. The arm stops, the command the model had already chosen is refused, and the run carries on with your message in front of the model. |
| 3 | **Follow-up** | After a run, say "now put it back". The new run is told the earlier task and how it ended. |
| 4 | **Voice** | Hold to talk. Speech becomes text in the browser and takes the same path as typing. "Stop" takes RUA's own stop path. |
| 5 | **Operator advice** | Type one line of advice. It is kept word for word and used from the next run on. |
| 6 | **Lessons you control** | A switch beside every lesson, and one switch for all of them. Nothing is turned off automatically. |
| 7 | **A track record per lesson** | Each lesson counts the runs it was part of and how many completed. One that has not helped after three runs is flagged. |
| 8 | **Runs compared** | Every run records turns, seconds, lessons used and operator messages. The panel shows the last six side by side. |
| 9 | **Corrections become lessons** | The agent is asked to turn each mid-run correction into advice that would have avoided it. |
| 10 | **Lessons sent once** | Lessons go into the system prompt, not into every observation, so they are not paid for again on each turn. |
| 11 | **One conversation in the thread** | Your message appears in the run thread where you said it, between the robot's steps. Lessons the run wrote close the thread. |
| 12 | **New lessons are marked** | A lesson that has just arrived is outlined and tagged New for a few seconds. |
| 13 | **Turns as two bars** | Average model turns with lessons against without, drawn as soon as there is one finished run of each. |
| 14 | **What changed, per run** | Each run says in words what it used: "used 2 lessons, 1 correction, wrote 1 lesson". |
| 15 | **It can talk back** | An optional switch reads new lessons and the robot's reply aloud. |
| 16 | **Large text** | An optional switch enlarges the operator blocks for a big screen. |

Why this should make runs faster and more accurate with no training, and what to measure: [docs/WHY.md](docs/WHY.md).

## Innovation highlights
- **Built into the SDK, not on top of it.** One patch on RUA's own viewer and agent loop, in the viewer's own interface style. RUA's 207 tests still pass.
- **Memory with no training.** Lessons are plain text the agent writes when it finishes. Nothing is trained, fine-tuned or demonstrated.
- **Steering reuses what RUA already had.** RUA can stop an arm without holding control, and its loop already knows how to recover from an interruption. We treat an operator message as one, so a spoken correction needs no new control path.
- **A stale command never runs.** A move the model chose before the operator spoke is refused, and the model is shown the message first.
- **Memory you can measure.** One switch runs a task with no lessons, every run logs turns and time, and every lesson keeps its own track record.
- **The operator stays in charge.** Lessons are readable, each has a switch, and nothing is turned off automatically.
- **Lessons cost tokens once.** They go into the system prompt, not into every observation.
- **Hardware worked around, not swapped.** Six motors that all answered to the same number were renumbered through the arm's own cables, without taking the arm apart. A runaway base motor was diagnosed with a script that cuts power after ten degrees of travel. Both are written up in [docs/ARM.md](docs/ARM.md).
- **A path to robot skills.** A lesson list plus a saved action sequence is a skill. RUA can already compile and import the second half. See [From lessons to robot skills](#from-lessons-to-robot-skills).

## How it works
Everything sits inside RUA's example viewer and agent loop. Nothing new runs beside it.

```mermaid
flowchart TB
    OP(["Operator: voice or text"]) --> PANEL["Operator panel in RUA's viewer"]
    PANEL -->|"message to a run"| RM["Run manager"]
    PANEL <-->|"read, add, switch"| LS[("lessons.json")]
    RM --> LOOP["Agent loop"]
    LS -->|"lessons that are on, sent once"| LOOP
    LOOP <-->|"turns"| GEM["Gemini 4"]
    LOOP -->|"robot tools"| ST["RUA station"]
    ST --> ARM["SO-101 arm"]
    LOOP -->|"finish reports lessons"| LS
```

### Steering a run that is already moving
```mermaid
sequenceDiagram
    participant O as Operator
    participant V as Viewer server
    participant L as Agent loop
    participant G as Gemini 4
    participant S as RUA station
    L->>G: observation
    G-->>L: move command
    L->>S: run it
    O->>V: "guard on your right, go left"
    V->>L: operator message
    L->>S: stop the arm
    Note over L: a command chosen before the message is refused
    L->>G: fresh observation, message on top
    G-->>L: new command
    L->>S: run it
```

### How a lesson is made and used
```mermaid
flowchart TB
    FIN["Run ends with finish"] -->|"up to five lessons"| FILE[("lessons.json")]
    ADV["Operator types one line of advice"] --> FILE
    COR["Operator corrects the run in flight"] -->|"turned into advice"| FIN
    FILE -->|"lessons that are switched on"| NEXT["Next run starts with them"]
    NEXT -->|"each use and each completion is counted"| FILE
    FILE -->|"three uses and no completion"| FLAG["Flagged in the panel"]
```

## Constraints and how we worked around them
| Constraint | Workaround |
|-----------|------------|
| Every run starts from zero | Lessons written at the end of a run and loaded into the next |
| A moving robot can only be stopped, not redirected | A message stops the arm, drops the stale command, and the run carries on |
| Each request is a fresh conversation | A follow-up run is told the last task and how it ended |
| The model is slow and every turn costs tokens | Lessons are sent once per run. `finish` asks for what worked with its numbers, so a later run can batch its moves. |
| No way to tell whether memory helps | One switch runs with no lessons. Every run logs turns and time. |
| No training time, no demonstrations | Memory is plain text. Nothing is trained or fine-tuned. |
| Our arm arrived with all six motors on the same number | Renumbered them one at a time through the arm's own cables, without taking it apart. See [docs/ARM.md](docs/ARM.md). |
| Our arm has 7.4 V motors and RUA expects 12 V | A copy of RUA's profile with only the supply window changed. See `scripts/station_7v4.sh`. |

## Numbers
Only things we measured. Nothing here is a target.

| What | Number | How |
|------|--------|-----|
| Tests passing | 221 | RUA's own 207 plus 14 of ours, `pnpm test:viewer`, 29 Nov 2026 |
| Time for the whole suite | 3.7 s | Same run |
| Size of the patch | 20 files, 1,479 lines added, 25 removed | `git apply --numstat rua/argonomy.patch`, against RUA 0.1.11 |
| New files in RUA | 5 | Lesson store, operator panel, three test files |
| New dependencies | 0 | The patch touches no `package.json` |
| Fresh build from this repo | Passes | `scripts/setup_rua.sh` into an empty folder, then the test suite |
| Python reference checks | 9 of 9 | `python3 tests/test_argonomy.py` |
| Motors renumbered on our arm | 6 of 6 | Each answers cleanly: 10 of 10 position reads |
| Runs with Gemini 4 on a real arm | 0 so far | See [What is real](#what-is-real-what-is-simulated) |

## Before and after, row by row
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

The right-hand column is code that passes tests with a scripted model. What it does with a real model on a real arm is still to be measured.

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

| Step | Command or action |
|------|-------------------|
| Station, real arm | Follow Hebbian's [getting-started guide](https://github.com/Hebbian-Robotics/rua/blob/v0.1.11/docs/getting-started.md) |
| Station, our 7.4 V arm | `scripts/station_7v4.sh --local-only-no-remote-cameras` |
| Station, no arm | `uvx --from hebbian-rua==0.1.11 rua serve --profile so101-sim-only-no-real-arm --no-physics-stand-in --local-only-no-remote-cameras --no-recording` |
| Viewer | `cd rua-checkout && pnpm start:viewer` |
| Model key | Paste a Gemini key into the viewer's Settings |

Our follower arm's calibration is in `arm-configs/`. How it was set up, and how to fix an arm whose motors all answer as number 1, is in [docs/ARM.md](docs/ARM.md).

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
based on Hebbian's full phone client. It keeps the camera, lens, zoom, and
orientation controls and targets 720p at 30 fps. Actual frame rate and latency
depend on the phone and network.
Set `HEBBIAN_PHONE_PAGE_URL` to that URL in the private `loops/.env`, restart
the RUA station or stand-in, and create a new invite. The station generates
the QR code for the selected page. Keep the invite private: its
URL fragment contains a one-hour LiveKit publishing token.

## Tests
```sh
cd rua-checkout && pnpm test:viewer
```
Last run on 29 Nov 2026: 221 passed in 3.7 s. That is RUA's own 207 tests plus 14 of ours, in `examples/typescript/agent/tests/operator-memory.test.ts`, `examples/typescript/viewer/server/tests/lessons.test.ts` and `examples/typescript/viewer/tests/task-thread.test.ts`. They use a scripted model and a scripted station. No key, no arm.

| Our tests cover | File |
|-----------------|------|
| Lessons reach the system prompt once, and `finish` reports new ones | `operator-memory.test.ts` |
| A follow-up run is told about the run before it | `operator-memory.test.ts` |
| A message sent while the model is thinking cancels its command and is shown to it | `operator-memory.test.ts` |
| Each operator message forces one fresh observation | `operator-memory.test.ts` |
| A lesson from one run reaches the next, until it is switched off | `lessons.test.ts` |
| A run with lessons off gets none, and each run records what memory gave it | `lessons.test.ts` |
| Each lesson keeps a track record of uses and completions | `lessons.test.ts` |
| Operator advice is used like any other lesson | `lessons.test.ts` |
| A message to a run that has ended is refused | `lessons.test.ts` |
| Lessons on disk survive a restart, skip duplicates and remember their switch | `lessons.test.ts` |
| The thread shows the task, the operator's message, the reply and the lesson in order | `task-thread.test.ts` |
| A run with no messages and no lessons reads as before | `task-thread.test.ts` |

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
| `viewer/src/features/agent/operator-panel.tsx` | New. Three blocks in the same style as the viewer's Run options: talk to the robot, lessons, runs compared. |
| `viewer/src/features/agent/task-thread.tsx` | Operator messages and written lessons appear in the run thread |
| `viewer/src/features/agent/agent-control.tsx`, `use-agent-run.ts`, `agent-api.ts` | Wire the panel in |
| `viewer/web/index.html` | Allow local camera previews |

| New route | Does |
|-----------|------|
| `GET /api/lessons` | Lists every lesson with its switch and track record |
| `POST /api/lessons` | Adds operator advice |
| `POST /api/lessons/:id` | Switches one lesson on or off |
| `POST /api/runs/:id/messages` | Steers an active run |
| `POST /api/runs` with `followUpOf` | Starts a follow-up run |
| `POST /api/runs` with `useLessons: false` | Runs with no lessons, for comparison |

## What is real, what is simulated
| Part | Status on 29 Nov 2026, 14:50 SGT |
|------|-----------------------------------|
| Lessons, steering, follow-up in RUA's agent and viewer server | Real code. Tested with a scripted model and station. |
| Operator panel in the viewer | Real. Opened in a browser on our arm's station, lessons added from the page. |
| Hold to talk | Written. Not yet tried with a microphone. |
| A run with Gemini 4 | Not yet done |
| A run on a real SO-101 with cameras, in the Argonomy viewer | Not yet done |
| Our follower arm (serial 5C93149043) | Motors numbered, calibrated, and recognised by a RUA station. It cannot be enabled: the base motor runs away when switched on, and RUA correctly refuses. Tests show the fault is in that motor. See [docs/ARM.md](docs/ARM.md). |
| Loops workbench and phone camera | Merged from teammates' branches. Not re-run by the patch's author after the merge, apart from the RUA patch it carries. |

## Repository layout
| Path | What |
|------|------|
| `rua/argonomy.patch` | The whole extension, as one patch on RUA 0.1.11 |
| `scripts/setup_rua.sh` | Clone RUA, apply the patch, build the viewer |
| `scripts/station_7v4.sh` | Start a station for our 7.4 V arm |
| `scripts/motors.py` | Read and renumber the arm's motors |
| `arm-configs/` | Our arm's calibration and the 7.4 V profile |
| `loops/` | Loops workbench, studio and `rua_eval` |
| `docs/WHY.md` | The gaps addressed, speed and accuracy with no training, what to measure, demo tasks |
| `docs/ARM.md` | Our arm: setup, the fixes, and the open base motor fault |
| `HABIT-policy-training/` | Pinned submodule, training code for the HABIT dataset |
| `setup/rua_hackathon_skill/` | Hebbian's hackathon setup guide, kept for reference |
| `argonomy/`, `run.py`, `web/`, `tests/` | An earlier Python prototype of the same behaviour on a fake table. Not part of the demo. `python3 tests/test_argonomy.py` runs its 9 checks. |

## Next steps
Where to take it after the hackathon. None of this is built yet.

- Group lessons into named skills, one per job, loaded only when relevant.
- Save the working action sequence as a program, which RUA can already compile and move between arms.
- Send the patch to Hebbian as a pull request.

## License
MIT. See [LICENSE](LICENSE). RUA is MIT licensed by Hebbian Robotics.
