# Details

Back to the [README](../README.md).

## The two ideas
**1. In-context learning instead of teleoperation.** A VLA policy learns a task from teleoperated demonstrations: a person drives the robot by hand, many times, for each task. An RUA agent needs none of that, because Gemini 4 plans through RUA's tools. What it lacked was a way to keep what it learns: RUA's example viewer starts every run with a fresh conversation. Argonomy lets the operator correct the robot in plain words, during a run or after it, and keeps the lesson for every later run. Nothing is trained.

**2. Composition on the spot.** A lesson is a sentence, not a set of weights tied to one robot's action representation. Every agent run reads the same lessons, whichever arm it drives through RUA, and RUA itself can run one action sequence across several arms so they move together. So a second arm can be added without retraining anything. We have measured the first idea on one simulated arm; sharing lessons across two physical arms is built on the same path but has not been run yet.

## What it looks like
The left picture is RUA's task panel as shipped. The right one and the wide one are the same viewer with Argonomy.

<table>
<tr><th width="50%">RUA 0.1.11 as shipped</th><th width="50%">With Argonomy</th></tr>
<tr>
<td align="center" valign="top"><img src="img/before-panel.jpg" alt="RUA's task panel as shipped: a task box and the line Each task starts a new run; history is not carried over" height="560"></td>
<td align="center" valign="top"><img src="img/after-panel.png" alt="The task panel with Argonomy: blocks for talking to the robot and for lessons kept between runs, each with its own switch" height="560"></td>
</tr>
<tr><td colspan="2" align="center"><img src="img/after-runs.png" alt="The Runs compared panel: a one-line takeaway, turns, seconds and input tokens with and without lessons, turns in each run, a labelled timeline, and a table of the latest runs" width="100%"></td></tr>
</table>

## On the table
Our SO-101 follower on the day, from the team's phone footage: three frames a few seconds to a minute and a half apart, as the arm moves toward the box.

<table>
<tr>
<td><img src="img/so101-1.jpg" alt="The SO-101 arm upright on the table beside the wooden box, with the operator at a laptop" width="100%"></td>
<td><img src="img/so101-2.jpg" alt="The SO-101 arm reaching out toward the wooden box" width="100%"></td>
<td><img src="img/so101-3.jpg" alt="The SO-101 arm extended along the table edge" width="100%"></td>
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

## Quick start notes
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
| Memory, steering, follow-up | Working with `gemini-4-neon` on RUA's simulated arm: 39 of 39 runs completed. See [Results](RESULTS.md). |
| Operator panel | Working in the browser, in RUA's viewer |
| A measured run on a physical SO-101 with cameras | Not yet done. The frames in [On the table](#on-the-table) show the hardware; the benchmark is on the simulated arm. |
| Hold to talk, read aloud | Written. Not yet tried with a microphone or speakers. |
| Hands-free voice with Gemini Live | Checked against the real Live API from Node: greeting, small talk with no action, a task, a mid-run question answered from progress notes, a correction, spoken 48 kHz audio ("Robot, pick up the red cube" became a `tell_robot` call, "Stop!" a `stop_robot` call) and spoken replies. The switch and the microphone worklet were checked in the viewer. Tried in Chrome on 29 Nov 2026, 16:18 SGT: the operator said "Can you put the Kit Kat onto the tray?" and Live started that run on the stand-in arm. Not yet tried on a physical arm. |
| Runs compared panel | Working in the browser with the benchmark runs |
| Loops workbench, including two arms | Merged into `main`. Its own 53 tests pass. |
| Our own follower arm | Motors numbered and calibrated, but it cannot be enabled: its base motor runs away when powered. See [ARM.md](ARM.md). |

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
| `docs/RESULTS.md`, `docs/ARCHITECTURE.md`, `docs/DETAILS.md` | Full results, architecture and project details moved out of the README |
| `docs/WHY.md` | Gaps addressed, before and after row by row, the path to robot skills, what to measure |
| `video/` | The demo video, 69 seconds, no audio |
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
