# Loops workbench: agent loops on a real SO-101

Entry point: `loops/loops.sh`. It swaps agent loops (rua_eval's gemini_amp / gemini_harness / embo / react)
and the Argonomy viewer on one real SO-101 arm, through a Hebbian RUA 0.1.11 station.

## First time on a new machine
1. Install: git, node 24 + pnpm, uv (Python 3.12), and plug in the arm + wrist camera.
2. `cd loops && ./setup.sh` (also fetches the HABIT submodule; or clone with `--recurse-submodules`) — builds both viewers, syncs rua_eval, creates `loops/.env`.
3. Put `GEMINI_API_KEY=...` and the LiveKit project's `LIVEKIT_URL`, `LIVEKIT_API_KEY`, and `LIVEKIT_API_SECRET` in `loops/.env`. Never commit it.
4. `./loops.sh station && ./loops.sh viewer all && ./loops.sh ui`, then open http://127.0.0.1:8790/.

## Layout
| Path | What |
|---|---|
| `loops/loops.sh` | `station`, `sim`, `viewer [stock\|argonomy\|all]`, `ui`, `run <loop> "task"`, `status`, `stop ...` |
| `loops/loops_ui.py` + `loops_studio.html` | Studio on :8790: config / camera+arm / prompt panes. `/viewer/` = RUA viewer with an in-page Stock\|Argonomy switch; `/v/<name>/` = each viewer's API |
| `loops/rua_eval/` | Agent architectures (Python, uv). `docs/agent_architectures.html` documents deviations from the references |
| `loops/rua/` | Stock RUA viewer (gitignored; setup.sh clones it at a pinned commit + `patches/stock-viewer-csp.patch`) |
| `rua-checkout/` (repo root) | Argonomy RUA viewer (gitignored; `scripts/setup_rua.sh` = v0.1.11 + `rua/argonomy.patch`) |
| `loops/.loops/` | Logs of the background processes |
| `HABIT-policy-training/` (repo root) | Git submodule pinned to HABIT-dataset/HABIT-policy-training: π0.5 (`PI05/`, OpenPI) and GR00T N1.6 (`Gr00t-N1.6/`) fine-tuning on the HABIT dataset. Upstream code, unmodified; see its README. Training needs a CUDA GPU, not the Mac. To change it, fork upstream and repoint the submodule |
| [loops-phone-camera](https://github.com/QuangHPV/loops-phone-camera) | Full Hebbian phone client with lens and zoom controls, targeting 30 fps. Set `HEBBIAN_PHONE_PAGE_URL=https://quanghpv.github.io/loops-phone-camera/` in the private `.env` and restart the station |

Ports: station 8792 (media 8781), stand-in arm 8892 (media 8881), two-arm stand-in 8893 (media 8883),
stock viewer 8793, Argonomy viewer 8794, studio 8790.

## Two arms and a person (HABIT-style, Route A)
Modelled on https://habit-dataset.github.io/: two arms, a person present in every episode, in one of three roles.
Code: `loops/rua_eval/rua_eval/shared_space.py` (tests: `tests/test_shared_space.py`); docs: rua_eval README, "Two arms and a person".
- `./loops.sh sim2`, then `SIM=2 ./loops.sh run harness "..."`: two stand-in arms `left`/`right`, no hardware.
- `HUMAN_ROLE=collaborator|coworker|supervisor` on `./loops.sh run` (or the studio's "Person in the workspace"):
  role rules plus a `wait_for_human` tool; coworker also turns on the guard (`GUARD=0/1` overrides).
- The guard checks a camera with Gemini during every move (`GUARD_CAMERA`, default `front`; `GUARD_MODEL`, default
  gemini-4-hydrogen) and stops every arm when a person reaches in. A check takes 3-5 s (measured), so checks overlap; it is
  NOT a safety device. Keep moves slow near people.
- `ARMS` defaults to every arm the station serves, so the same commands work for one arm or two.
- Two real arms: register both with RUA's SO-101 setup, then `./loops.sh profile2 <left serial> <right serial>` writes
  `loops/profiles/so101-two-arms.toml` (gitignored: it holds this machine's ports). Measure the bases and set
  `[base_poses]` before powered motion, then
  `PROFILE=profiles/so101-two-arms.toml CAMERAS="left_wrist=USB HD Camera;right_wrist=USB HD Camera#2;front=<name>" ./loops.sh station`.
  `CAMERAS` entries are `name=<camera name>`, `<name>#2` for the second camera of that name, or a device number.
- Phone exo camera (LiveKit): phones need LiveKit Cloud (`lk cloud auth`, or `LIVEKIT_URL=wss://…`,
  `LIVEKIT_API_KEY`, `LIVEKIT_API_SECRET` in `loops/.env`); loops.sh then starts the station on LiveKit
  (`LIVEKIT=0/1` overrides), otherwise local-only. `./loops.sh phone exo` prints a one-hour invite URL; the
  feed is `phone_exo`. `PHONES=exo ./loops.sh run ...` adds it to the agent's cameras, and the guard prefers it.
  Every camera in a run is required by the lease: if the phone drops, RUA stops the arms.
- Target task: a person collaborating with both arms, zero-shot (no training) in-context learning with one
  Gemini model driving both arms: `PHONES=exo HUMAN_ROLE=collaborator ./loops.sh run harness "..."`.
- RUA 0.1.11 limits: a two-arm profile shares ONE set of joint offsets and gripper endpoints (the generator uses the
  left arm's and prints how far the right's differ); RUA's own `preview_pose` previews only the selected arm
  (shared_space routes it by an `arm` argument).
- Not done yet: the studio's arm pane and enable/disable buttons, and the viewers' agents, still assume one arm named `arm`.
  The hardware profile was checked with `rua config` against a copy of the registry, not on two physical arms.

## Things to know
- Claude Code / Codex sessions instead of the Gemini API loop (Embo-Harness style): `./loops.sh run claude-harness|codex-harness|claude-amp|codex-amp "task"` (also in the studio). The CLI owns the model calls with your CLI login; the robot tools reach it over MCP (`rua_eval/mcp_proxy.py` → `bridge.py`) with its own tools off; nudges resume the same session. `CLI_MODEL` picks the model (default: the CLI's). Two arms, `HUMAN_ROLE` and the guard work as for the Gemini loops; `MAX_TURNS` counts tool calls. The hackathon entry itself must use Gemini.
- Hardware: the arm is named `arm` on the station. macOS renumbers cameras, so
  `loops.sh station` finds the wrist camera by name (`WRIST_CAMERA_NAME`, default "USB HD Camera") or `WRIST_CAMERA=<n>`.
  With LiveKit configured, the studio creates private phone invites. Its camera pane is a grid of every station
  camera (live WebRTC video when LiveKit carries it, JPEG snapshots otherwise) plus `BROWSER_CAMERAS`
  (`name=<device label>;...`, opened by the browser, shown to you only). Its "Agent camera" picker: *every
  camera* (default) = `CAMERAS` plus each `phone_*` streaming when the run starts (sent as `PHONES`); one name =
  only that camera (`CAMERA=<name> ./loops.sh run ...` does the same from the terminal).
  `./loops.sh sim` uses LiveKit when it is configured (else local-only), so a phone can stream to the
  no-hardware stand-in before the real arm is connected.
  The original arm's USB serial was 5B7B014478; another arm needs its own RUA calibration.
- `./loops.sh run amp|harness|embo|react "task"` runs `rua_eval run --backend real --start-joints current`;
  the operator answers prompts in the terminal. Don't run it while a viewer agent run is going (both would drive the arm);
  leave Manual mode in the viewer first.
- After a rua_eval run the arm stays holding (torque on).
- `SIM=1 ./loops.sh run ...` dry-runs against RUA's no-physics stand-in (`./loops.sh sim`).
- Both viewers need `blob:` in the CSP `img-src` for local camera previews (in both patches).
- rua_eval tests: `cd loops/rua_eval && uv run pytest`. `tests/conftest.py` stands in for 0.1.11's native
  layer when a test passes no lease.
- Changing the Argonomy viewer: edit in `rua-checkout/`, then regenerate the patch from there:
  `git ls-files -z --others --exclude-standard examples | xargs -0 git add -N && git diff --binary > ../rua/argonomy.patch`
- Reference implementations (not vendored): https://github.com/DravenALG/Embo-Harness and
  https://github.com/apple-aiml-research/ml-amp.
- Overrides: `GEMINI_MODEL`, `MAX_TURNS`, `MAX_SECONDS`, `START`, `STOCK_RUA`, `ARGONOMY_RUA`, `LOOPS_UI_PORT`.
