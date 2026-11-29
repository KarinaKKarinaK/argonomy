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

Ports: station 8792 (media 8781), stand-in arm 8892 (media 8881), stock viewer 8793, Argonomy viewer 8794, studio 8790.

## Things to know
- Hardware: the arm is named `arm` on the station. macOS renumbers cameras, so
  `loops.sh station` finds the wrist camera by name (`WRIST_CAMERA_NAME`, default "USB HD Camera") or `WRIST_CAMERA=<n>`.
  With LiveKit configured, the studio creates private phone invites and can select a `phone_<label>` feed for preview and agent runs.
  `./loops.sh sim` also uses LiveKit, so a phone can stream to the no-hardware stand-in before the real arm is connected.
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
