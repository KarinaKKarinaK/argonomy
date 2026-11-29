# rua_eval

Benchmark RUA agent architectures and loops on simulated SO-101 tasks. Every
agent gets the same seeded scenes, the same RUA tools and the same budget, and
is scored from the simulator's physics, never from its own report.

```
python -m rua_eval run --agent react --model <gemini-model-id> --tasks touch,draw --seeds 0-9
                │
                ├─ per episode: arm to start pose → seeded scene → agent → physics score
                ├─ agents/  one file per architecture (scripted, react, … yours)
                └─ tasks.py touch · push · draw · stack · sort
```

## Run

Start the simulation, then run an agent from this directory:

```sh
../so101_sim/run_sim.sh &                        # station + MuJoCo
uv run python -m rua_eval tasks                  # what each task asks
uv run python -m rua_eval run --agent scripted --seeds 0-4
uv run python -m rua_eval run --agent react --model <gemini-model-id> --seeds 0-4
uv run python -m rua_eval summarize              # compare every run in run/
uv run pytest                                    # loop checks with a fake Gemini
```

The `react` agent needs `GEMINI_API_KEY` in `../.env`.

### Without an API key: Claude Code or Codex

```sh
uv run python -m rua_eval run --agent claude_code --model sonnet --tasks touch --seeds 0-4
uv run python -m rua_eval run --agent codex --tasks touch --seeds 0-4      # --model optional
```

These drive the robot with your Claude Code or ChatGPT login. The setup:

- **Mac and real robot:** see `SETUP.md` (`--backend real` asks an operator to set
  and judge each scene).
- **Robot tools only.** The CLI gets the RUA tools plus `finish` as one MCP server
  (`mcp_proxy.py`). Its own shell and file tools are off.
- **The evaluator stays in charge.** It holds the lease, runs every call through
  `bridge.py`, attaches a fresh observation after each action and enforces
  `--max-turns` as a tool-call budget.
- **Isolated sessions.** Each episode runs in a fresh empty directory under
  the system temp directory (`RUA_EVAL_AGENT_DIR` overrides it), outside any project, so no
  CLAUDE.md, settings or session history reach the agent.

Episodes use your plan's usage limits; a touch episode took about 145k input
tokens with Codex, mostly images. The hackathon requires Gemini, so use these to
rank prompt, tool and loop ideas, then confirm the winners with Gemini.

Each run writes `run/<time>-<agent>/`:

| File | Contents |
| --- | --- |
| `results.jsonl` | One line per episode: success, error in mm, claimed success, time, turns, tokens |
| `transcripts/<task>-<seed>.jsonl` | Each turn's tool calls and results |
| `images/<task>-<seed>-<camera>.jpg` | Final camera views |
| `videos/<task>-<seed>.mp4` | With `--record`: every camera side by side, real time, 10 fps (needs ffmpeg) |

`summarize` reports success rate, **false+** (the agent claimed success but the
physics says no), mean error, seconds and turns per agent, model and task.

## Two arms and a person (HABIT-style)

[HABIT](https://habit-dataset.github.io/) records two arms working with a person present in
every episode, in three roles. `rua_eval/shared_space.py` gives the Gemini agents (`react`,
`gemini_harness`, `gemini_amp`, `embo*`) that setting without training:

```sh
uv run python -m rua_eval run --backend real --agent gemini_harness --model <id> \
  --arm left,right --human-role supervisor --instruction "put the cup where I point" ...
```

| Option | Effect |
| --- | --- |
| `--arm left,right` | `action_sequence` steps take an `arms` map: the arms in one step move together, planned and clearance-checked by the station. `preview_pose` takes `arm` (RUA's previews only the selected arm; this routes it). A reset mirrors the start pose for `right`, so the arms swing apart. |
| `--human-role collaborator` | Take turns: act only after seeing the person finish their step; handover rules. |
| `--human-role coworker` | Never move toward the person; retract and wait. Turns the guard on. |
| `--human-role supervisor` | Wait for the person's gesture, say what it indicates, act on exactly that. |
| any role | Adds `wait_for_human(until="change"\|"clear", max_seconds)`: watches the cameras and returns when the scene changes and settles, or (with the guard) when nobody is near. |
| `--guard` / `--no-guard` | During every move, checks a camera (`GUARD_CAMERA`, default `front`, else the first) with `GUARD_MODEL` (default `gemini-4-hydrogen`); when a person reaches in, every arm is stopped and the result starts `YIELDED`. A check that fails says so in the result. |

Measured: a guard check takes 3-5 s on the hackathon models, so checks overlap (a verdict about
every 0.8 s, each a few seconds old). A stop halts both arms within 0.2 s on the stand-in. It
is not a safety device; keep moves slow near people. `results.jsonl` records `arms`,
`human_role` and `yields` (moves the guard stopped).

## Tasks

| Task | Difficulty | Success, from simulator state |
| --- | --- | --- |
| `touch` | easy | Tool point 5–35 mm above the named cube, within 15 mm horizontally. Tests perception among distractors. |
| `push` | medium | The cube ends inside a 6 cm magenta zone. Pushing or picking both count. |
| `draw` | medium | A virtual marker inks the paper below 20 mm. Ink must average within 5 mm of the shape's outline and cover 80% of it. |
| `stack` | hard | One cube rests on another. Needs a real grasp. |
| `sort` | hard | Every black (faulty) nut is inside the basket. No steel nut is in it, and none moved more than 30 mm. From a real SO-101 demo; the instruction gives no coordinates. |
| `retrieve` | hard | The cube ends inside an 8 cm pink square within reach. It starts 520–540 mm out, past the arm's reach, so the agent must use the hook beside it. Idea A in `../docs/ideas.md`. |

`sort` recreates Hebbian's demo, "the black nuts are faulty, remove them into
the basket", in which the agent used the table and wrist cameras. Run it with
the wrist camera too:

```sh
uv run python -m rua_eval run --agent react --model <gemini-model-id> --tasks sort \
    --camera front --camera top --camera wrist --seeds 0-9 --max-turns 60
```

Each seed has 1–3 black and 2–3 steel nuts. The error column is the black
nuts' mean distance from the basket center.

Scripted baseline, 5 seeds each: `touch` 5/5. Its `push` and `stack` plans fail
(the cube slides off the push line; the jaws don't hold the cube), so those two
are open problems rather than proven-feasible tasks. Its `sort` plan
passes 20/20 (seeds 0–19), about 12 s per nut. The grasp it needed:

- **Orientation.** Jaws point straight down, tilted outward only as far as
  `preview_pose` needs to reach. Near the base, the solver's own orientation tilts
  the gripper back into the shoulder.
- **Jaw sides.** The fixed jaw is 19 mm from the nut's center on the base side, and
  the moving jaw closes from outside. Pointing down, it opens along jaw yaw + 180°.
- **Heights.** Grasp at 12 mm and carry at 75 mm. A vertical lift to 110 mm hits a
  joint limit.
- **Speed.** Big moves are capped at 60°/s; full speed from the start pose trips
  the effort guard.

Its `retrieve` plan passes 20/20 (seeds 0–19), about 20 s each, and the cube
ends 4 mm from the square's center. The station's `preview_pose` puts the
cube's near face 38 mm or more out of reach on every seed. What the plan needed:

- **The hook.** An L-shaped white stick (`../so101_sim/world.py`): a 320 mm
  handle beside the cube and an 88 mm crossbar just behind it. The handle is 24 mm
  wide because, fully closed, the jaw tips still leave about 17 mm between them
  near the table; a 14 mm handle was never squeezed.
- **Grasp straight down.** Tilted, the jaw yaw must follow the reach direction,
  so the jaws close along the handle. Only pointing down can they close across
  it, and pointing down reaches about 260 mm at grasp height (a 40 mm approach
  height reaches farther than 60 mm). Yaw 270°, with the fixed jaw on the
  handle's -Y side, 16 mm from its center; grasp at 12 mm.
- **Two strokes.** One stroke can't go nearer the base than 170 mm, where the
  gripper body meets the table, so the plan drags 60–70 mm (from about 245 mm out),
  lets go, grasps the handle again at the same x and drags again. Waypoints every
  10 mm at 40°/s; no trips.
- **Staged.** The crossbar starts behind the cube. Placing the hook there first
  is left for harder variants.

## Add an architecture

1. Copy `rua_eval/agents/react.py` to a new file and rename the class and `name`.
2. Change what you're testing:
   - `instructions`: the system prompt
   - `tools_for`: which RUA capabilities the model gets (`map_tools`, extra tools like `finish`)
   - `run`: the loop
3. Register it in `rua_eval/agents/__init__.py`.

With `claude_code` and `codex`, you can vary the prompt (`CLI_PREAMBLE`,
`INSTRUCTIONS`) and the tools (subclass `CliAgent` and change `run`), but the loop
belongs to the CLI. To change the loop itself, use a Gemini agent like `react`.
4. Run it on the same tasks and seeds as the baseline, then `summarize`.

An agent receives an `EpisodeContext` (`agents/base.py`): the instruction,
station, lease, cameras, budget and a `log()` for its transcript. `context.sim`
and `context.setup` expose the true scene and exist for baselines only. An
agent under test must not read them; on hardware they don't exist.

## Architectures worth comparing

- **react:** the baseline, RUA's quickstart loop.
- **verify:** before accepting `finish`, a second model call compares before and
  after images (and `observe` with `source=last_sequence`). Target: the false+ column.
- **plan-act:** one call writes a step plan, then the loop executes it and replans
  on a limited or failed step.
- **compile-check:** compile each `action_sequence` first with
  `station.compile_action_sequence`, and feed diagnostics and `preview_pose`
  answers back before anything moves.
- **code-as-policy:** the model writes Python against the robot tools. This style
  scored 67% vs 35% for plain tool calls on SO-101 Bench. Implemented as `*_amp`,
  below.
- **recover** (`claude_code_recover`, `react_recover`, in `agents/recovery.py`):
  adds a `recover` tool that power-cycles a tripped arm. Torque goes off for an
  instant, then on again holding where the arm settled, which drops every load;
  the arm sags a few millimeters. It works only while a trip is active, at most 3
  times per episode, and `summarize` reports uses in the `recov` column.
- **search** (`search_oracle` with Gemini, `search_oracle_claude` with your Claude
  Code login; `agents/search.py`): the test-time search + memory + verification
  loop from `../docs/Notes_for_thang.md`, for pick-into-basket tasks.
  1. The model picks which objects to move, from camera images in which each object
     is ringed and labeled, plus close-up crops (`perception.py`).
  2. For each object, the model proposes 4 grasps. The loop drops any that
     `preview_pose` can't reach, that wouldn't put the object between the jaws,
     that pass near another object, or that repeat a failed try. It runs the
     model's best survivor.
  3. The loop checks the lift and the basket, power-cycles after a trip, and
     records what failed for the next round.

  **Its perception is an oracle.** Object positions come from the simulator under
  anonymous ids, so the model still has to tell from the images what each object
  is. Compare it with other oracle agents, not with camera-only agents like `react`.

  `sort`, seeds 0–19, Claude Sonnet: **20/20**, with no false claims. Episodes took
  44 s on average with 3 model calls. 35 of 37 nuts went in on the first grasp, and
  steel nuts moved at most 5 mm. The first version scored 18/20; fixing its two
  failures produced this result:
  - **Fixed jaw on the nut.** The model kept placing the fixed jaw 11–12 mm from the
    nut's center, onto its corners. Of the grasps chosen under 13 mm, 28 of 52
    tripped. The check now requires 15–28 mm, and the prompt says why.
  - **Waypoints out of reach.** The loop's fixed approach (60 mm) and lift (75 mm)
    heights were a few millimeters out of reach. It now tries lower approach
    points and a tilted or lower lift; the grasp pose stays the model's.

  For comparison, on the same seeds: `claude_code` 1/5 and `claude_code_recover`
  0/5 (camera only), `scripted` 20/20 (true positions, no model).
- **embo** (`embo`, `embo_plan`, `embo_notes`; `agents/embo.py`): react plus two
  harness options from Embo-Harness (`../Embo-Harness`, arXiv 2611.31201).
  `embo` has both, `embo_plan` and `embo_notes` one each, and `react` neither, so
  the four runs make an ablation.
  - **plan:** one observe-only call writes up to 8 subgoals, each with a completion
    condition visible in the cameras or robot state. The action turns get a
    `complete_subgoal` tool, and its result names the next subgoal. `finish` still
    ends the episode. An unusable plan logs `plan_failed`, and the episode runs
    without one.
  - **notes:** SO-101 reminders (`rua_eval/prompts/so101_notes.md`), appended to the
    system prompt. `EmboAgent(model, notes_file=...)` takes another file, so an
    outer loop can rewrite the notes and compare versions.

  The planning call counts against `--max-turns`. Embo-Harness's other options
  (async inference, joint or delta actions, a VLA tool) need a paused simulator or an
  action model, so they are left out.

  ```sh
  for agent in react embo_notes embo_plan embo; do
      uv run python -m rua_eval run --agent $agent --model <gemini-model-id> \
          --tasks touch,push,stack --camera front --camera wrist --seeds 0-9
  done
  uv run python -m rua_eval summarize
  ```
- **harness** (`codex_harness`, `claude_code_harness`, `codex_harness_joints`;
  `agents/harness.py`): the CLI agents with what fits RUA from Embo-Harness's
  ablation table (arXiv 2611.31201):
  - Reasoning effort raised to high (`--effort`, `model_reasoning_effort`).
  - `finish(success=false)` is refused up to 2 times while 8 or more calls remain;
    success claims are always accepted.
  - If the CLI stops without calling `finish`, the same session is resumed with the
    calls left, up to 2 times. Its saved session file is deleted after the episode.
  - `_joints` also lets steps give joint targets.

  `retrieve`, front, top and wrist cameras, 40 calls:

  | Agent | Seeds 0–2 | Seeds 0–4 | Mean calls |
  | --- | --- | --- | --- |
  | `codex` | 1/3 | | 10 |
  | `claude_code` (Sonnet) | 2/3 | | 37 |
  | `codex_harness` | 3/3 | 5/5 | 16 |
  | `codex_amp` | 3/3 | 7/7 on seeds 0–6 | 21 |

  No seed failed every time. One refusal saved seed 3: on its 13th call Codex gave
  up ("I could not grasp or move the white piece"), and it succeeded on its 28th. On the other passes neither rule
  fired, so the rest of the gain is effort or chance.

  Already covered by RUA: two or more views at 640×480, matching the table's best
  resolution, and short action sequences, where agents use 1–4 steps per call
  anyway. Higher resolution: `run_sim.sh --width 1280 --height 960`.
- **amp** (`codex_amp`, `claude_code_amp`, and `*_amp_practice`; `agents/code.py`):
  Apple's AMP1 ("On Agentic Manipulation Policies", cloned by hand into
  `third_party/ml-amp`), on top of the harness rules.
  - The CLI gets `python` and `finish`. `python` runs code in a persistent kernel
    where RUA's tools are `robot.<tool>(...)`, so one call can move, look and
    check several times.
  - The kernel (`rua_eval/kernel.py`) runs in bwrap (Linux only). It has no
    network, no project sources and no home directory, and reaches the robot
    only through the evaluator.
  - Images reach the model only through `show()`. Every result starts with the
    calls and seconds left. The prompt is `prompts/amp1_rua.md`, adapted from
    AMP1's.
  - `_practice` adds AMP1+'s memory: `run/workspaces/<agent>/` is `./workspace`
    in every episode. After scoring, the same session is resumed for a debrief:
    it hears only the official success and how the episode ended, then edits the
    workspace. Start over by deleting the folder.
  - Not adapted: depth, camera calibration and AMP1's perception SDK (scene
    model, segmentation, IK, collision checks). Also not adapted: pausing while
    the model thinks, since RUA runs in real time.
  - `codex_amp` passed `retrieve` seeds 0–6 (7/7). It averaged 21 calls,
    164 s and 0.94M input tokens. There were no refusals or nudges, and no false
    claims. The code made about one robot call per `python` call (21 robot calls
    on average), so the gain over `codex_harness` (5/5) is not from batching.
  - Smoke test: `codex_amp_practice` passed `retrieve` seed 0 in 18 calls
    (25 robot calls) and 120 s. It used 0.65M input tokens, plus 0.94M for the
    debrief, which resumes the full image history.
- **memory:** `*_amp_practice` above. To measure it, run seeds 0–9 twice and
  compare the second pass.
- **perception tool:** Gemini points at or boxes an object, and a tool maps pixels
  to table coordinates. The simulator's camera poses are known; on hardware they
  need calibration.

## Limits

- **Simulation does not validate hardware.** Treat sim results as a ranking of
  ideas, not as hardware success rates.
- **Episodes run one at a time** against a single simulation.
- **SO-101 constraints:**
  - The tool point is the fixed jaw's tip.
  - Far from the base, the arm needs a tilted approach.
  - Jaw yaw follows the reach direction.
  - Contact with the table or objects trips the effort guard.
- **Agents can't clear a trip.** After the effort guard trips, the station refuses
  motion until the effort drops. If the arm stays loaded (a jaw jammed against a
  wall while the gripper still squeezes), the episode is over: the agent tools
  have no enable or recovery call. The `*_recover` agents add one; see below.
  The evaluator's reset re-enables the arm. If the direct path
  back trips again (for example, the wrist camera mount pressed into the upper
  arm), it backs out with slow single-joint moves first.
