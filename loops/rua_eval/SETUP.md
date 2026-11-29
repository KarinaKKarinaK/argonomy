# Setting up rua_eval on a Mac: agents, Gemini, real robot

This package holds the agent architectures from `rua_eval`. They run against a RUA
station: the simulator on Linux, or a physical SO-101 on a Mac. The simulator is not
included. Read `README.md` for the full design, and `docs/agent_architectures.html`
for one diagram per agent.

## What's in it

| Agent | What it is | Needs |
| --- | --- | --- |
| `codex`, `claude_code` | The CLI runs the loop; the robot tools reach it over MCP. | Codex / Claude Code login |
| `codex_harness`, `claude_code_harness` | Plus effort high. Early give-ups are refused, at most 2 times, and the session is resumed if the CLI stops without `finish`. | same |
| `codex_amp`, `claude_code_amp` | Code as policy, after Apple's AMP1. The model drives the robot from Python in a sandboxed kernel. | same, plus a sandbox (below) |
| `*_amp_practice` | Plus a memory folder, kept across episodes and updated after each one. | same |
| `react`, `embo`, `embo_plan`, `embo_notes` | Our loop over the Gemini API. `embo*` add planning and SO-101 notes. | `GEMINI_API_KEY` |

The other agents in the package are for comparison only. `scripted` and `search_oracle*` read the simulator's
true state, so they cannot run on hardware.

Results so far, in the MuJoCo simulator with 3 cameras and 40 tool calls:

| Agent | `retrieve` | `sort` | `stack` |
| --- | --- | --- | --- |
| `codex_amp` | 7/7 | 3/5 | 2/5 |
| `codex_harness` | 5/5 | being run | being run |
| `codex` | 1/3 | | |
| `claude_code` | 2/3 | 1/5 | |

**Not tested on a Mac or on hardware yet.** Steps marked "check" are where it can fail.

## 1. Packages

1. Install [uv](https://docs.astral.sh/uv/), then, from this folder:

   ```sh
   uv sync
   ```

   This installs `hebbian-rua==0.1.2` from PyPI. Its prebuilt wheel supports macOS 14+ on
   Apple Silicon, and includes the RUA station (`uv run rua serve`).
2. Log in to the agent CLIs you will use. They run on the account's subscription and need no API key.
   - Claude Code: install it, run `claude` once and log in.
   - Codex: install the Codex CLI, run `codex` once and log in with ChatGPT.
3. Check the code without a robot:

   ```sh
   uv run pytest -q tests/test_code.py tests/test_real.py tests/test_harness.py
   ```

   `tests/test_code.py` checks the `*_amp` kernel's sandbox. On macOS it uses `sandbox-exec`, with a profile written
   for macOS that has not been run there yet:
   - no network except the kernel's own socket;
   - no reads or writes in your home directory, except Python, the venv, the kernel file and the episode folder.

   **Check:** if those tests fail, either fix the profile in `rua_eval/agents/code.py`
   (`macos_profile`), or run supervised with the sandbox off: `export RUA_EVAL_KERNEL_SANDBOX=off`.

Each episode runs the CLI in a fresh empty folder under the system temp directory. That keeps your
own `CLAUDE.md`, settings and history out of the agent's context. `RUA_EVAL_AGENT_DIR` moves it.

## 2. Gemini API (hackathon account)

1. In a separate Chrome profile, log in to AI Studio with the temporary account.
2. Open `aistudio.google.com/api-keys` and copy the Tier 3 key. If there is none, click "Import project"
   and then "Create API key".
3. Put the key in a `.env` file in this folder or a parent folder. `rua_eval` looks upward from the
   directory you run it in.

   ```sh
   echo 'GEMINI_API_KEY=<key>' >> .env && chmod 600 .env
   ```

   Never commit or push it: a leaked key gets the whole project's keys disabled.
4. Find the exact model IDs:

   ```sh
   uv run python -c "from hebbian_rua.client.environment import load_environment; load_environment(); from google import genai; print([m.name for m in genai.Client().models.list()])"
   ```

5. Run Gemini agents with `--model <id>`. If you get 429 errors, raise the spend cap at
   `aistudio.google.com/spend`. If you get 503 errors, use an older model. The account is deleted after
   the hackathon, so keep nothing only there.

## 3. Real robot

> **Updated 29 Nov 2026 for the hackathon arm.** The steps below predate RUA 0.1.11. What changed:
>
> - `pyproject.toml` now pins `hebbian-rua[gemini]==0.1.11`, matching the station. 0.1.2 lacks
>   `filter_sequence_actions`.
> - Calibrate with `uvx --from hebbian-rua rua so101 setup` (RUA's own tool), not LeRobot. The station then
>   finds the arm by USB serial, with no profile file needed. It names the arm `arm`, so pass `--arm arm`
>   (the default `follower` is wrong here).
> - `--instruction "..."` runs any task you set up and judge. `--start-joints current` skips the reset move,
>   whose swung-aside pose points a wrist-only camera away from the table.
> - On the Gemini API, `gemini_amp` is `*_amp` and `gemini_harness` is `*_harness`. `embo` and `react` were
>   already on Gemini.
> - `../loops.sh` wraps all of this: `../loops.sh station`, `../loops.sh run amp "task"`,
>   `../loops.sh viewer stock|argonomy`. See `docs/agent_architectures.html` for how each loop deviates from
>   Embo-Harness and AMP1.

Follow RUA's own guides for the arm. They ship with the `hebbian-rua` source:
`docs/hardware.md`, `docs/so101-calibration.md` and `docs/cameras.md`.

1. **Calibrate.** Calibrate the SO-101 follower with LeRobot. Then write a private profile, e.g.
   `~/.config/rua/so101.toml`:

   ```toml
   extends = "so101-soft-gripper-camera"   # or "so101" for the stock gripper, no wrist camera
   name = "my-so101"

   [feetech]
   ports = { follower = "/dev/cu.usbmodemXXXX" }
   calibration_ids = { follower = "<your LeRobot calibration id>" }
   joint_signs = [1, 1, 1, 1, 1]
   joint_offsets_radians = [0.0, 0.0, 0.0, 0.0, 0.0]
   ```

2. **Start the station** with three cameras named as `rua_eval` expects:

   ```sh
   uv run rua serve --profile ~/.config/rua/so101.toml --camera front=0 --camera top=1 --camera wrist=2
   ```

   Allow camera access for your terminal in System Settings. **Check** which device index is which camera.
   Place `front` facing the arm across the table, and `top` looking down on the workspace, as in simulation.
   LiveKit credentials are optional; without them the agent still gets camera snapshots.
3. **Verify before enabling.** With torque off, move each joint and the gripper by hand. Compare them with
   `http://127.0.0.1:8792/state`: signs, offsets, endpoints and gripper travel. Keep a physical power cutoff
   in reach.
4. **Run an episode** with an operator at the terminal:

   ```sh
   uv run python -m rua_eval run --backend real --agent codex_amp --tasks retrieve --seeds 0 \
       --camera front --camera top --camera wrist --max-turns 40 --max-seconds 600
   ```

   For each episode, the terminal asks you to:
   - clear the arm's path (the arm then moves to its start pose);
   - place the printed layout (millimeters, base frame: +X forward, +Y left);
   - say whether the task was done.

   The tasks were made for simulated objects: colored 25 mm cubes, nuts and a basket, and an L-shaped hook.
   Use physical stand-ins. `uv run python -m rua_eval tasks` lists them.
5. **Safety.**
   - The reset moves the arm to a fixed start pose (`START_JOINTS` in `rua_eval/runner.py`, swung to the
     side and raised) at about 57°/s. **Check** that this pose is clear and safe on your table first.
   - Watch every episode and cut power if anything goes wrong.
   - The station's guards cover only the configured geometry, not unknown objects.
   - After an effort-limit trip, the agent cannot recover the arm; re-enable it yourself before the next episode.

Results go to `run/<time>-<agent>/`: `results.jsonl`, transcripts, final camera images and, with
`--record`, videos.
