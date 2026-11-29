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

For a faster phone stream, this repo includes `docs/phone-camera/`, a small
publisher that targets 30 fps at 640 × 480 by default and sends the camera
track directly, without a canvas copy. Host that directory over HTTPS. With
GitHub Pages, select **Deploy from a branch**, `main`, `/docs` in the repo's
Pages settings; the phone URL is then
`https://karinakkarinak.github.io/robotics-hackathon-singapore/phone-camera/`.
Set `HEBBIAN_PHONE_PAGE_URL` to that URL in the private `loops/.env`, restart
the RUA station or stand-in, and create a new invite. The station generates
the QR code for the selected page. The phone page shows actual sent fps and
network round trip time. It uses no microphone. Keep the invite private: its
URL fragment contains a one-hour LiveKit publishing token.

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
