<h1 align="center">Argonomy</h1>

<p align="center">
  <b>In-context learning and on-the-spot composition for robot agents on Hebbian RUA.</b><br>
  No teleoperation and no training. You tell the robot once, and it keeps it.
</p>

<p align="center">
  <img alt="Built on Hebbian RUA 0.1.11" src="https://img.shields.io/badge/Hebbian_RUA-0.1.11-1f2937">
  <img alt="Model: Gemini 4" src="https://img.shields.io/badge/model-Gemini_4-175bc8">
  <img alt="Arm: SO-101" src="https://img.shields.io/badge/arm-SO--101-9b4d10">
  <img alt="230 tests" src="https://img.shields.io/badge/tests-230-137749">
  <img alt="39 of 39 runs completed" src="https://img.shields.io/badge/Gemini_runs-39_of_39_completed-137749">
  <img alt="MIT license" src="https://img.shields.io/badge/license-MIT-684ab4">
</p>

<p align="center">
  <a href="docs/video/argonomy-demo.mp4">Demo video</a> &nbsp;|&nbsp;
  <a href="#results">Results</a> &nbsp;|&nbsp;
  <a href="#quick-start">Quick start</a> &nbsp;|&nbsp;
  <a href="#how-it-works">How it works</a> &nbsp;|&nbsp;
  <a href="#status">Status</a> &nbsp;|&nbsp;
  <a href="docs/WHY.md">Design notes</a>
</p>

<p align="center">
  <a href="docs/video/argonomy-demo.mp4"><img src="docs/img/argonomy-demo.gif" alt="Clip from the demo video: the SO-101 arm on the table, then an operator correction mid-move in RUA's viewer, then the lesson kept for later runs" width="720"></a><br>
  <sub>13 seconds from the <a href="docs/video/argonomy-demo.mp4">69 second demo video</a>. Click for the full video.</sub>
</p>

<table align="center">
<tr>
<td align="center"><h2>39 / 39</h2>runs with Gemini 4 completed</td>
<td align="center"><h2>3 &rarr; 2</h2>model turns on a repeated task</td>
<td align="center"><h2>42%</h2>fewer input tokens</td>
<td align="center"><h2>0</h2>hours of teleoperation or training</td>
</tr>
</table>

<p align="center"><sub>Measured on 29 November 2026 through the patched RUA viewer, on RUA's simulated arm. Details in <a href="#results">Results</a>.</sub></p>

RUA's example viewer states its own limits: "Multi-turn user prompting, steering an active run with additional instructions, and memory between runs are outside the example's scope." Argonomy adds all three to RUA's viewer and agent loop, as one patch. Built at the Hebbian x Gemini Robotics and Physical AI Hackathon, Singapore, 29 November 2026.

## The two ideas
**1. In-context learning instead of teleoperation.** A VLA policy learns a task from teleoperated demonstrations: a person drives the robot by hand, many times, for each task. An RUA agent needs none of that, because Gemini 4 plans through RUA's tools. What it lacked was a way to keep what it learns: RUA's example viewer starts every run with a fresh conversation. Argonomy lets the operator correct the robot in plain words, during a run or after it, and keeps the lesson for every later run. Nothing is trained.

**2. Composition on the spot.** A lesson is a sentence, not a set of weights tied to one robot's action representation. Every agent run reads the same lessons, whichever arm it drives through RUA, and RUA itself can run one action sequence across several arms so they move together. So a second arm can be added without retraining anything. We have measured the first idea on one simulated arm; sharing lessons across two physical arms is built on the same path but has not been run yet.

## What it looks like
The left picture is RUA's task panel as shipped. The right one and the wide one are the same viewer with Argonomy.

<table>
<tr><th width="50%">RUA 0.1.11 as shipped</th><th width="50%">With Argonomy</th></tr>
<tr>
<td align="center" valign="top"><img src="docs/img/before-panel.jpg" alt="RUA's task panel as shipped: a task box and the line Each task starts a new run; history is not carried over" height="560"></td>
<td align="center" valign="top"><img src="docs/img/after-panel.png" alt="The task panel with Argonomy: blocks for talking to the robot and for lessons kept between runs, each with its own switch" height="560"></td>
</tr>
<tr><td colspan="2" align="center"><img src="docs/img/after-runs.png" alt="The Runs compared panel: a one-line takeaway, turns, seconds and input tokens with and without lessons, turns in each run, a labelled timeline, and a table of the latest runs" width="100%"></td></tr>
</table>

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

The run figures are from the benchmark in [Results](#results), on RUA's simulated arm.

## On the table
Our SO-101 follower on the day, from the team's phone footage: three frames a few seconds to a minute and a half apart, as the arm moves toward the box.

<table>
<tr>
<td><img src="docs/img/so101-1.jpg" alt="The SO-101 arm upright on the table beside the wooden box, with the operator at a laptop" width="100%"></td>
<td><img src="docs/img/so101-2.jpg" alt="The SO-101 arm reaching out toward the wooden box" width="100%"></td>
<td><img src="docs/img/so101-3.jpg" alt="The SO-101 arm extended along the table edge" width="100%"></td>
</tr>
</table>

These frames show the hardware. The measured runs in this README are on RUA's simulated arm.

## What it adds
| Capability | What happens |
|------------|--------------|
| **Memory between runs** | When the agent finishes it reports up to five lessons. They are kept in `lessons.json` and sent, once, at the start of every later run. |
| **Steering in flight** | Say or type a correction while the arm moves. The arm stops, the command the model had already chosen is refused, and the run carries on with your message in front of the model. |
| **Follow-up** | After a run, say "now put it back". The new run is told the earlier task and how it ended. |
| **Operator control** | Every lesson is readable, has its own switch and a track record of the runs it was in. One switch turns all lessons off. You can add your own advice in one line. |
| **Measurement** | Every run records turns, seconds, tokens, lessons used and corrections. A Runs compared panel under the scene charts turns, seconds and input tokens with lessons against without, turns run by run, and a timeline of runs with operator messages marked. |
| **Lessons stay short** | An agent lesson that mostly repeats a kept one is not stored again. A run is given at most 8: operator advice first, then the most proven. |
| **Voice** | Hold to talk for input. Optionally, lessons and replies are read aloud. |
| **Hands-free voice with Gemini Live** | Press "Talk hands-free" and talk to the robot like a coworker, from the very first task. It greets you, asks when a request is vague, answers questions such as "what are you doing?" while it works, takes corrections mid-run, and stops when you say stop. Questions and small talk get an answer, not an action. Live calls the panel's own actions as tools (tell the robot, stop, keep advice, status), so it never moves the arm itself. A spoken "stop" is also matched in the browser, and a robot update Live is passing on can never start or redirect a run. |

The panel uses the viewer's own blocks, fonts and components. Nothing in RUA's interface is removed. Three things of RUA's own are changed: the line "Each task starts a new run; history is not carried over" now says that lessons are, the Provider and Model pickers lose a small inset so they line up with the blocks below, and a Runs compared panel is added under the scene.

## Results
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

## Quick start
Needs git, Node 22.22 or newer, pnpm and [uv](https://docs.astral.sh/uv/).

```sh
scripts/setup_rua.sh          # clones RUA 0.1.11, applies rua/argonomy.patch, builds the viewer
```

| Then | Command |
|------|---------|
| Station, real arm | See Hebbian's [getting-started guide](https://github.com/Hebbian-Robotics/rua/blob/v0.1.11/docs/getting-started.md) |
| Station, no arm | `uvx --from hebbian-rua==0.1.11 rua serve --profile so101-sim-only-no-real-arm --no-physics-stand-in --local-only-no-remote-cameras --no-recording` |
| Viewer | `cd rua-checkout && pnpm start:viewer`, then open http://127.0.0.1:8793/viewer/ |
| Model key | Paste a Gemini key in the viewer's Settings, or put `GEMINI_API_KEY=` in `rua-checkout/.env`. Hands-free voice uses the same key. |
| Hands-free voice | Press "Talk hands-free" under "Talk to the robot" and allow the microphone. Typing or holding to talk also starts the first task. It uses `gemini-3.8-live`; set `GEMINI_LIVE_MODEL` to use another. |

Scroll the right panel to "Talk to the robot". If `pnpm install` fails with "Failed to switch pnpm", run `node install.js` inside `~/Library/pnpm/.tools/pnpm/12.16.1/node_modules/pnpm` and try again.

## How it works
Everything sits inside RUA's example viewer and agent loop. Nothing new runs beside it.

```mermaid
flowchart TB
    OP(["Operator: voice or text"]) --> PANEL["Operator panel in RUA's viewer"]
    OP <-->|"speech, hands-free"| LIVE["Gemini Live, in the browser"]
    LIVE -->|"tools: tell, stop, keep advice"| PANEL
    PANEL -->|"message to a run"| RM["Run manager"]
    PANEL <-->|"read, add, switch"| LS[("lessons.json")]
    RM --> LOOP["Agent loop"]
    LS -->|"lessons that are on, sent once"| LOOP
    LOOP <-->|"turns"| GEM["Gemini 4"]
    LOOP -->|"robot tools"| ST["RUA station"]
    ST --> ARM["SO-101 arm"]
    LOOP -->|"finish reports lessons"| LS
```

Steering reuses two things RUA already had: an arm can be stopped without holding control, and the loop already recovers from an interruption. An operator message is treated as one.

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

### API added to the viewer server
| Route | Does |
|-------|------|
| `GET /api/lessons` | Lists every lesson with its switch and track record |
| `POST /api/lessons` | Adds operator advice |
| `POST /api/lessons/:id` | Switches one lesson on or off |
| `POST /api/runs/:id/messages` | Steers an active run |
| `POST /api/runs` with `followUpOf` | Starts a follow-up run |
| `POST /api/runs` with `useLessons: false` | Runs with no lessons, for comparison |
| `POST /api/voice/session` | Returns a single-use Gemini Live token, so the browser never holds the viewer's key |

### Files the patch touches
All paths are under `examples/typescript/` in RUA. 28 files, 2,780 lines added, 28 removed, no new dependencies.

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
| `viewer/server/src/voice-token.ts` | New. Mints a single-use Gemini Live token, valid 30 minutes, with the viewer's key or the one saved in Settings |
| `viewer/src/features/agent/live-voice.ts` | New. The Live conversation: microphone in, voice out, tool calls answered, interruptions handled |
| `viewer/src/features/agent/pcm-capture-worklet.js` | New. Turns microphone audio into a steady stream of 16-bit PCM chunks for Live. Bundled under a content hash, so a browser never runs a stale copy. |
| `viewer/src/features/agent/operator-panel.tsx` | Also: the "Talk hands-free" button, silent progress notes to Live, and one path for typed and spoken messages that also starts the first task |
| `viewer/server/src/server.ts`, `main.ts` | Also: `POST /api/voice/session` |

## Tests
```sh
cd rua-checkout && pnpm test:viewer
```
230 tests: RUA's own 207 plus 23 of ours. They use a scripted model and a scripted station, so they need no key and no arm. On 29 Nov 2026, 16:40 SGT, all 23 of ours passed and 228 of 230 overall. Two of RUA's own tests in `typescript-client/tests/station-connection.test.ts` time out at 5 s on one of our machines, in a plain terminal too. The patch does not touch that client or those tests, and they passed in an earlier run.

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
| An agent lesson that rewords a kept one is dropped; operator advice never is | `lessons.test.ts` |
| The thread shows the task, the operator's message, the reply and the lesson in order | `task-thread.test.ts` |
| A run with no messages and no lessons reads as before | `task-thread.test.ts` |
| A voice token is minted with the viewer's key, else the browser's, and a refusal is a gateway error | `server.test.ts` |
| Voice tokens are single use, short lived and carry no setup | `server.test.ts` |
| The Live setup asks for audio, transcribes the operator and declares the tools | `live-voice.test.ts` |
| Live server messages are read into audio, transcripts, tool calls and cancellations | `live-voice.test.ts` |
| Microphone audio survives the trip to base64 and back | `live-voice.test.ts` |
| A run step reaches Live without its result, and long steps are cut | `live-voice.test.ts` |
| The microphone worklet keeps sending chunks after the first | `pcm-capture-worklet.test.ts` |

## Status
| Part | State on 2 Dec 2026. Everything was last run on 29 Nov 2026, the day of the hackathon. |
|------|-----------------------------------|
| Memory, steering, follow-up | Working with `gemini-4-neon` on RUA's simulated arm: 39 of 39 runs completed. See [Results](#results). |
| Operator panel | Working in the browser, in RUA's viewer |
| A measured run on a physical SO-101 with cameras | Not yet done. The frames in [On the table](#on-the-table) show the hardware; the benchmark is on the simulated arm. |
| Hold to talk, read aloud | Written. Not yet tried with a microphone or speakers. |
| Hands-free voice with Gemini Live | Checked against the real Live API from Node: greeting, small talk with no action, a task, a mid-run question answered from progress notes, a correction, spoken 48 kHz audio ("Robot, pick up the red cube" became a `tell_robot` call, "Stop!" a `stop_robot` call) and spoken replies. The switch and the microphone worklet were checked in the viewer. Tried in Chrome on 29 Nov 2026, 16:18 SGT: the operator said "Can you put the Kit Kat onto the tray?" and Live started that run on the stand-in arm. Not yet tried on a physical arm. |
| Runs compared panel | Working in the browser with the benchmark runs |
| Loops workbench, including two arms | Merged into `main`. Its own 53 tests pass. |
| Our own follower arm | Motors numbered and calibrated, but it cannot be enabled: its base motor runs away when powered. See [docs/ARM.md](docs/ARM.md). |

### Known limits
- Near-duplicates are found by shared words and numbers, not meaning. Two different lessons about the same positions can be taken for one.
- Agent lessons carry positions in millimetres. They suit the arm and layout they were learned on, not another.
- Every operator message stops the arm, even one that does not change the plan. With hands-free voice, so does any stray speech Live passes on as an instruction, which is why voice stays off until you press "Talk hands-free".
- A hands-free voice session ends at Live's time limit and voice turns off. Press "Talk hands-free" again to continue.
- A follow-up carries the previous task and its last line, not its whole plan.
- The new routes are as open as RUA's own run routes. Keep the viewer on a trusted network.

## Repository
| Path | What |
|------|------|
| `rua/argonomy.patch` | The whole extension, as one patch on RUA 0.1.11 |
| `scripts/setup_rua.sh` | Clone RUA, apply the patch, build the viewer |
| `scripts/compare_runs.py` | Turns, seconds and tokens with and without lessons, from saved runs |
| `scripts/station_7v4.sh`, `scripts/motors.py`, `arm-configs/` | Our 7.4 V arm: station start, motor numbering, calibration |
| `docs/WHY.md` | Gaps addressed, before and after row by row, the path to robot skills, what to measure |
| `docs/video/` | The demo video, 69 seconds, no audio |
| `docs/ARM.md` | Our arm: setup, fixes and the open base motor fault |
| `loops/`, `docs/LOOPS.md` | Loops workbench: a studio for comparing agent loops on one or two arms, with a phone camera over LiveKit |
| `HABIT-policy-training/` | Pinned submodule: training code for the HABIT dataset |
| `prototype/` | An early Python prototype of the same behaviour on a fake table. Not part of the demo. |

## Next steps
None of this is built yet.

- A timeline inside each run: model thinking, arm moving and operator messages as bars. With two arms, one row per arm, which is also the base for scheduling work across them.
- Group lessons into named skills, one per job, loaded only when relevant, and merge near-duplicates.
- Save the working action sequence as a program, which RUA can already compile and move between arms.
- Send the patch to Hebbian as a pull request.

## License
MIT. See [LICENSE](LICENSE). RUA is MIT licensed by Hebbian Robotics.
