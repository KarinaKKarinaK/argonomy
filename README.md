# Argonomy

In-context learning and on-the-spot composition for robot agents on Hebbian RUA. No teleoperation and no training: you tell the robot once, and it keeps it.

[Demo video](docs/video/argonomy-demo.mp4) | [Results](docs/RESULTS.md) | [Architecture](docs/ARCHITECTURE.md) | [Details](docs/DETAILS.md) | [Design notes](docs/WHY.md)

<a href="docs/video/argonomy-demo.mp4"><img src="docs/img/argonomy-demo.gif" alt="Clip from the demo video: the SO-101 arm on the table, then an operator correction mid-move in RUA's viewer, then the lesson kept for later runs" width="720"></a>

<sub>13 seconds from the 69 second demo video. Click for the full video.</sub>

Built at the Hebbian x Gemini Robotics and Physical AI Hackathon, Singapore, 29 November 2026.

## What it does
RUA's example viewer states its own limits: "Multi-turn user prompting, steering an active run with additional instructions, and memory between runs are outside the example's scope." Argonomy adds all three to RUA's viewer and agent loop, as one patch.

- **Memory between runs:** the agent reports up to five lessons when it finishes. They are kept in `lessons.json` and sent once at the start of every later run.
- **Steering in flight:** say or type a correction while the arm moves. The arm stops, the stale command is refused, and the run carries on with your message in front of the model.
- **Follow-up:** after a run, say "now put it back". The new run is told the earlier task and how it ended.
- **Operator control:** every lesson is readable, has its own switch and a track record. You can add your own advice in one line.
- **Voice:** hold to talk, or talk hands-free with Gemini Live. Live calls the panel's own actions as tools, so it never moves the arm itself.

## How it works
- Everything sits inside RUA's example viewer and agent loop. Nothing new runs beside it.
- Gemini 4 plans through RUA's tools, so no teleoperated demonstrations are needed.
- A lesson is a sentence, not a set of weights, so every run reads the same lessons whichever arm it drives.
- Steering reuses what RUA already had: an arm can be stopped without holding control, and the loop already recovers from an interruption.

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

Steering sequence, API routes and the files the patch touches: [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md).

## Results
Measured on 29 November 2026 through the patched viewer with `gemini-4-neon`, on **RUA's simulated arm** (no physics, no camera). These show the software path working with a real model, not yet a physical arm.

| Repeated simple task | RUA 0.1.11 viewer | With Argonomy |
|---|---|---|
| Model turns | 3.0 | 2.0 |
| Seconds | 27.1 | 17.1 (37% less) |
| Input tokens | 16,965 | 9,916 (42% fewer) |

- 39 of 39 runs with Gemini 4 completed.
- On the longer task, lessons barely changed turns or time, but cut output tokens by about a third.
- 230 tests: RUA's 207 plus 23 of ours.

Full tables, caveats and checks: [docs/RESULTS.md](docs/RESULTS.md).

## Tech stack
TypeScript patch on Hebbian RUA 0.1.11 (agent loop and React viewer), Gemini 4 and Gemini Live, SO-101 arm. Python for the scripts and the Loops workbench.

## Run it locally
Needs git, Node 22.22 or newer, pnpm and [uv](https://docs.astral.sh/uv/).

```sh
scripts/setup_rua.sh    # clones RUA 0.1.11, applies rua/argonomy.patch, builds the viewer

# station with no arm
uvx --from hebbian-rua==0.1.11 rua serve --profile so101-sim-only-no-real-arm \
  --no-physics-stand-in --local-only-no-remote-cameras --no-recording

# viewer, then open http://127.0.0.1:8793/viewer/
cd rua-checkout && pnpm start:viewer
```

Paste a Gemini key in the viewer's Settings, or put `GEMINI_API_KEY=` in `rua-checkout/.env`. Then scroll the right panel to "Talk to the robot". For a real arm, see Hebbian's [getting-started guide](https://github.com/Hebbian-Robotics/rua/blob/v0.1.11/docs/getting-started.md). More setup notes and troubleshooting: [docs/DETAILS.md](docs/DETAILS.md#quick-start-notes).

Tests (no key and no arm needed): `cd rua-checkout && pnpm test:viewer`

## More
- [docs/RESULTS.md](docs/RESULTS.md): before and after in numbers, the full benchmark, behaviour checks
- [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md): diagrams, API added to the viewer server, files the patch touches
- [docs/DETAILS.md](docs/DETAILS.md): the two ideas, screenshots, hardware photos, capabilities, tests, status, known limits, repository map, next steps
- [docs/WHY.md](docs/WHY.md): gaps addressed and the path to robot skills
- [docs/ARM.md](docs/ARM.md): our SO-101 arm setup and its open base motor fault
- [docs/LOOPS.md](docs/LOOPS.md): Loops workbench for comparing agent loops on one or two arms

## License
MIT. See [LICENSE](LICENSE). RUA is MIT licensed by Hebbian Robotics.
