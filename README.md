<h1 align="center">Argonomy</h1>

<p align="center">
  <b>Memory, steering and follow-up for robot agents on Hebbian RUA.</b><br>
  You talk to the robot, and it gets better at the job.
</p>

<p align="center">
  RUA 0.1.11 &nbsp;·&nbsp; Gemini 4 &nbsp;·&nbsp; SO-101 &nbsp;·&nbsp; 229 tests &nbsp;·&nbsp; MIT
</p>

<p align="center">
  <a href="#results">Results</a> &nbsp;|&nbsp;
  <a href="#quick-start">Quick start</a> &nbsp;|&nbsp;
  <a href="#how-it-works">How it works</a> &nbsp;|&nbsp;
  <a href="#status">Status</a> &nbsp;|&nbsp;
  <a href="docs/WHY.md">Design notes</a>
</p>

<table>
<tr><th>RUA 0.1.11 as shipped</th><th>With Argonomy</th></tr>
<tr>
<td valign="top"><img src="docs/img/before-panel.jpg" alt="RUA's task panel as shipped: a task box and the line Each task starts a new run; history is not carried over" width="360"></td>
<td valign="top"><img src="docs/img/after-panel.png" alt="The task panel with Argonomy: blocks for talking to the robot, lessons kept between runs with a switch beside each, and runs compared" width="360"></td>
</tr>
</table>

RUA's example viewer states its own limits: "Multi-turn user prompting, steering an active run with additional instructions, and memory between runs are outside the example's scope." Argonomy adds all three to RUA's viewer and agent loop, as one patch. Built at the Hebbian x Gemini Robotics and Physical AI Hackathon, Singapore, 29 November 2026.

## What it adds
| Capability | What happens |
|------------|--------------|
| **Memory between runs** | When the agent finishes it reports up to five lessons. They are kept in `lessons.json` and sent, once, at the start of every later run. |
| **Steering in flight** | Say or type a correction while the arm moves. The arm stops, the command the model had already chosen is refused, and the run carries on with your message in front of the model. |
| **Follow-up** | After a run, say "now put it back". The new run is told the earlier task and how it ended. |
| **Operator control** | Every lesson is readable, has its own switch and a track record of the runs it was in. One switch turns all lessons off. You can add your own advice in one line. |
| **Measurement** | Every run records turns, seconds, lessons used and corrections. The panel draws turns with lessons against without. |
| **Voice** | Hold to talk for input. Optionally, lessons and replies are read aloud. |
| **Hands-free voice with Gemini Live** | Press "Talk hands-free" and talk to the robot like a coworker, from the very first task. It greets you, asks when a request is vague, answers questions such as "what are you doing?" while it works, takes corrections mid-run, and stops when you say stop. Questions and small talk get an answer, not an action. Live calls the panel's own actions as tools (tell the robot, stop, keep advice, status), so it never moves the arm itself. A spoken "stop" is also matched in the browser, and a robot update Live is passing on can never start or redirect a run. |

The panel uses the viewer's own blocks, fonts and components. Nothing in RUA's interface is removed. One line of its text is changed: "Each task starts a new run; history is not carried over" now says that lessons are.

## Results
Measured on 29 November 2026, 15:05 to 15:15 SGT, through the patched viewer with `gemini-4-neon` at low reasoning effort. The arm was **RUA's no-physics stand-in with no camera**, so these show the software path working with a real model. They say nothing yet about a physical arm.

**Lessons cut model turns on a repeated task.** Task: raise the gripper 50 mm, lower it back, finish. Runs alternated with lessons on and off.

| | Runs | Completed | Avg turns | Avg seconds | Avg input tokens | Avg output tokens |
|---|---|---|---|---|---|---|
| With lessons | 3 | 3 | 2.0 | 20.2 | 10,572 | 676 |
| Without lessons | 3 | 3 | 3.0 | 26.5 | 16,733 | 1,264 |

Three runs each is too few to claim a rate. Every run with lessons took 2 turns and every run without took 3.

| Check | What happened |
|-------|---------------|
| Advice reaches the model | Advice: "Always begin your final answer with the word READY." With lessons on, the reply began "READY." With lessons off, it did not. |
| The agent writes useful lessons | After its first motion run it wrote: "Execute both the raise to [391.4, 0, 276.5] mm and the return to [391.4, 0, 226.5] mm in a single two-step action_sequence". The next run did exactly that. |
| Steering | During a five-repeat task we sent "Change of plan: stop the raising and lowering. Open the gripper fully instead, then finish." Reply: "Followed the operator's updated instruction". Gripper read 1.0 afterwards. |
| Follow-up | Then "Now close it again." with no other context. Reply: "Closed the gripper". Gripper read 0.0. |
| Track record | The advice lesson showed "in 1 run, 1 completed" after its run. |

**A weakness the runs exposed:** the agent wrote a near-identical lesson after most runs, so six runs left eight agent lessons. Only exact duplicates are skipped today.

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
All paths are under `examples/typescript/` in RUA. 27 files, 2,428 lines added, 27 removed, no new dependencies.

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
229 tests: RUA's own 207 plus 22 of ours. They use a scripted model and a scripted station, so they need no key and no arm. On 29 Nov 2026, 15:30 SGT, all 22 of ours passed and 227 of 229 overall. Two of RUA's own tests in `typescript-client/tests/station-connection.test.ts` time out at 5 s on our machine, in a plain terminal too. The patch does not touch that client or those tests, they passed earlier the same day, and we have not found the cause.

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
| A voice token is minted with the viewer's key, else the browser's, and a refusal is a gateway error | `server.test.ts` |
| Voice tokens are single use, short lived and carry no setup | `server.test.ts` |
| The Live setup asks for audio, transcribes the operator and declares the tools | `live-voice.test.ts` |
| Live server messages are read into audio, transcripts, tool calls and cancellations | `live-voice.test.ts` |
| Microphone audio survives the trip to base64 and back | `live-voice.test.ts` |
| A run step reaches Live without its result, and long steps are cut | `live-voice.test.ts` |
| The microphone worklet keeps sending chunks after the first | `pcm-capture-worklet.test.ts` |

## Status
| Part | State on 29 Nov 2026, 15:15 SGT |
|------|-----------------------------------|
| Memory, steering, follow-up | Working with `gemini-4-neon` on RUA's stand-in arm. See [Results](#results). |
| Operator panel | Working in the browser |
| A run on a physical SO-101 with cameras | Not yet done |
| Hold to talk, read aloud | Written. Not yet tried with a microphone or speakers. |
| Hands-free voice with Gemini Live | Checked against the real Live API from Node: greeting, small talk with no action, a task, a mid-run question answered from progress notes, a correction, spoken 48 kHz audio ("Robot, pick up the red cube" became a `tell_robot` call, "Stop!" a `stop_robot` call) and spoken replies. The switch and the microphone worklet were checked in the viewer. Tried in Chrome on 29 Nov 2026, 16:18 SGT: the operator said "Can you put the Kit Kat onto the tray?" and Live started that run on the stand-in arm. Not yet tried on a physical arm. |
| Turns bars and the New mark in the panel | Written. Not yet looked at with real runs on screen. |
| Our own follower arm | Motors numbered and calibrated, but it cannot be enabled: its base motor runs away when powered. See [docs/ARM.md](docs/ARM.md). |

### Known limits
- Near-duplicate lessons pile up. Only exact repeats are skipped, and there is no cap on how many are sent.
- Every operator message stops the arm, even one that does not change the plan. With hands-free voice, so does any stray speech Live passes on as an instruction, so the switch is off by default.
- A hands-free voice session ends at Live's time limit and the switch turns off. Turn it on again to continue.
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
| `docs/ARM.md` | Our arm: setup, fixes and the open base motor fault |
| `loops/`, `docs/LOOPS.md` | Loops workbench: a studio for comparing agent loops on one arm, with a phone camera over LiveKit |
| `HABIT-policy-training/` | Pinned submodule: training code for the HABIT dataset |
| `argonomy/`, `run.py`, `web/`, `tests/` | An early Python prototype of the same behaviour on a fake table. Not part of the demo. |

## Next steps
None of this is built yet.

- Group lessons into named skills, one per job, loaded only when relevant, and merge near-duplicates.
- Save the working action sequence as a program, which RUA can already compile and move between arms.
- Send the patch to Hebbian as a pull request.

## License
MIT. See [LICENSE](LICENSE). RUA is MIT licensed by Hebbian Robotics.
