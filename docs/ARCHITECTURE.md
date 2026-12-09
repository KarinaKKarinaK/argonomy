# Architecture

Back to the [README](../README.md).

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
