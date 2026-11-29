# RUA hackathon setup

Use this skill with a coding agent to set up a physical RUA arm, connect LiveKit
cameras, and run the TypeScript browser viewer or RUA CLI using
a published RUA station and the matching release checkout.

## Clone skill and start your agent (recommended)

```sh
git clone https://github.com/Hebbian-Robotics/rua-hackathon-skill.git
cd rua-hackathon-skill
```

Start Codex, Claude Code, or Antigravity with this directory as the workspace.
Paste this prompt into the agent:

> Read `rua-hackathon-setup/SKILL.md` and follow it to help me set up my
> physical RUA arm for the hackathon.

The agent reads the skill directly from the checkout. You can also give an
agent the [skill file][skill] if it can open GitHub links.

## Install skill in your project (optional)

If you’ll use the skill across several sessions, run this from your hackathon
project folder with Node.js installed:

```sh
npx skills add Hebbian-Robotics/rua-hackathon-skill --skill rua-hackathon-setup
```

Select your coding agent if prompted. Open a new session in the same project
and enter the command or mention in the agent’s chat.

- **Codex CLI or IDE extension.** Type `$rua-hackathon-setup` and select it
  from the suggestions. Add a request such as “Set up my RUA arm with the
  browser viewer.”
  [Codex skills docs][codex-skills]
- **Claude Code.** Run `/rua-hackathon-setup`.
  [Claude Code skills docs][claude-skills]
- **Antigravity app or interactive CLI.** Run `/rua-hackathon-setup`.
  [Antigravity app skills docs][antigravity-skills] ·
  [Antigravity CLI skills docs][antigravity-cli-skills]

## Manual Setup

These steps set up the recommended TypeScript viewer with a physical SO-101
arm, its wrist camera, and LiveKit. You can follow them without a coding agent.
The viewer lets you run an agent, see cameras and run activity, control the arm
manually, and record sessions.

You need a Mac or Ubuntu machine, an SO-101 arm and wrist camera, internet
access, a LiveKit Cloud project, and an API key for one supported model provider.
On Windows, use Ubuntu under WSL2 and follow the [WSL2 USB guide](https://github.com/Hebbian-Robotics/rua/blob/main/docs/windows-wsl.md)
to make sure Ubuntu can see both the arm and camera. Ask the organizers about
LiveKit access and model-provider sponsorship; agent runs can use many tokens.

### 1. Install the prerequisites

Install Git, [uv](https://docs.astral.sh/uv/getting-started/installation/),
[Node.js](https://nodejs.org/en/download), [pnpm](https://pnpm.io/installation),
and the [LiveKit CLI](https://docs.livekit.io/reference/developer-tools/livekit-cli/).
Check that they are available in your terminal:

```sh
git --version
uv --version
uvx --version
node --version
pnpm --version
lk --version
```

Install FFmpeg for recording. On Ubuntu, run `sudo apt install ffmpeg`; on macOS
with Homebrew, run `brew install ffmpeg`. Verify the installation with
`ffmpeg -version`. See the [FFmpeg instructions](https://github.com/Hebbian-Robotics/rua/blob/main/docs/recording.md#install-ffmpeg)
for additional checks and other installation options.

### 2. Get the matching RUA checkout

From a directory where you want to keep the project, run:

```sh
git clone https://github.com/Hebbian-Robotics/rua.git rua-examples
cd rua-examples
rua_version="$(uv run --no-project --python 3.12 python -c 'import tomllib; print(tomllib.load(open("pyproject.toml", "rb"))["project"]["version"])')"
git checkout --detach "v$rua_version"
uvx --from "hebbian-rua==$rua_version" rua serve --help
```

The checkout and published station must use the same release. If the tag or
wheel is unavailable, use a published release tag and its matching wheel; do
not mix versions. Keep this terminal open: the commands below use `rua_version`.

If you are setting up again and `rua-examples` already exists, check that it is
a RUA checkout from the expected remote (`git remote -v`). Reuse it if suitable,
fetch tags with `git fetch --tags`, and run the commands above starting with
`cd rua-examples`. Preserve your changes and `.env`: if the checkout is dirty
and switching releases would affect your work, use a separate checkout instead.
If the directory is invalid or has a different remote, leave it intact and clone
into a different directory. Rerun the failed steps and checks below.

### 3. Connect and discover the arm

Connect the arm and wrist camera to the station host and remove the camera lens
cap. From the `rua-examples` checkout root, run:

```sh
arm_config_directory="$(pwd)/../so101-arm-configs"
git clone https://github.com/Hebbian-Robotics/so101-arm-configs.git "$arm_config_directory"
uvx --from "hebbian-rua==$rua_version" rua so101-discover --so101-config-directory "$arm_config_directory"
```

If the shared config directory already exists, verify it is the expected checkout
and reuse it instead of cloning. If it is clean, update it with
`git -C "$arm_config_directory" pull --ff-only`; preserve any local changes.
Check the discovered USB controller serial against the registry. If the arm has
matching setup and calibration, use those. If its serial is missing, ask an
organizer for help or calibrate it with:

```sh
uvx --from "hebbian-rua==$rua_version" rua so101 setup --setup-directory "$arm_config_directory"
```

Follow `docs/so101-calibration.md` in the checkout, perform the physical
calibration, and rerun discovery. Resolve an undetected arm or invalid registry
entry before continuing.

### 4. Connect LiveKit and build the viewer

In the same OS account that will run the station, sign in to LiveKit Cloud:

```sh
lk cloud auth
```

Complete sign-in in the browser and authorize the hackathon project. If you
have multiple projects, select the right one with
`lk project set-default PROJECT`, replacing `PROJECT` with its identifier.
The station reads the default project's credentials. Keep credentials private.
If you change projects later, restart the station and recheck video.

From the checkout root, check the required Node.js version in `.nvmrc` and
pnpm version in the `packageManager` field of `package.json`. Install or activate
those versions if needed, then build:

```sh
cat .nvmrc
node -p "require('./package.json').packageManager"
node --version
pnpm --version
pnpm install --frozen-lockfile
pnpm build
```

### 5. Start and verify the station

Support the arm, clear its workspace, supervise motion, and keep the physical
power cutoff accessible. From the checkout root, start the station:

```sh
uvx --from "hebbian-rua==$rua_version" rua serve --so101-config-directory "$arm_config_directory"
```

Leave it running. Open a second terminal in the same `rua-examples` checkout.
Set the version again from the checked-out release and run the read-only check:

```sh
rua_version="$(uv run --no-project --python 3.12 python -c 'import tomllib; print(tomllib.load(open("pyproject.toml", "rb"))["project"]["version"])')"
uvx --from "hebbian-rua==$rua_version" rua status --camera wrist
```

Wait briefly for startup and retry if necessary. Continue when the station
responds, arm feedback is fresh, the wrist camera returns a frame, and LiveKit
reports **connected, video published**. A successful exit alone does not mean
video is published. This check does not verify physical calibration or clearance.

If the wrist camera is missing, inspect the station output and run:

```sh
uvx --from "hebbian-rua==$rua_version" rua camera-devices
```

A registered camera is detected automatically when its config has a selector.
Otherwise stop the station and restart the command from step 5 with
`--camera wrist=DEVICE` appended, replacing `DEVICE` with the reported device
value. Check USB connections and LiveKit credentials as needed, then rerun
`rua status --camera wrist`. Ask an organizer if the arm, camera, or video
publication still fails. During an organizer-confirmed LiveKit outage, you can skip LiveKit CLI setup
and use the [local camera fallback](https://github.com/Hebbian-Robotics/rua/blob/main/docs/cameras.md#when-livekit-cloud-is-unavailable);
phone cameras and recording are unavailable in local fallback mode.

### 6. Open the viewer and run your first task

With the station still running, start the viewer from the second terminal:

```sh
pnpm start:viewer
```

Open [the viewer](http://127.0.0.1:8793/viewer/). In **Run a task**, choose a
provider and supported model from the viewer catalog, such as `gpt-6.2-astra`,
`claude-fable-5-2`, or `gemini-4-neon`. Follow **Set key** to enter your
provider's API key in the viewer; one provider is enough. Select the camera
views to share under **Run options**.

Before enabling the arm, check its physical calibration and clearance. **Enable**
turns on motor torque; **Disable** turns it off, so support the arm before
disabling it because it can drop under gravity. Under **Control mode**, select
**Agent**, select **Enable arm**, and wait for **holding**. If the arm is
already enabled in Manual mode, follow the [Agent mode instructions](https://github.com/Hebbian-Robotics/rua/blob/main/docs/getting-started.md#enable-the-arm-in-agent-mode)
to disable it safely before switching modes.

Enter this first prompt and select **Start task**:

> Describe what you can observe. Keep the arm and gripper still.

Check the response and scroll to **Run activity** to inspect the agent's
activity. The agent can command the arm, so supervise the run and keep **Stop
run** and the physical cutoff accessible. Under **Manual**, you can preview a
goal pose and optionally enable **Follow goal while dragging**; check the
preview and clearance before moving.

### 7. Record a run and try a phone camera

In the viewer, select **Record now** before a run and **Stop recording** after
it. Open **Recordings** to play it back. Alternatively, enable **Auto-record
when control starts** before starting a viewer task or manual control. Recordings
include arm telemetry and LiveKit video.

To add a wider view from your phone:

1. In the viewer, open **Workspace → Camera setup → Remote camera**. Enter a
   label such as `overhead` and select **Create invite**.
2. Scan the QR code with your phone, allow camera access, and tap **Start
   streaming**. Check the framing in the viewer.
3. To share the feed with the agent, select it under **Run options**. Keep the
   invite private. See `docs/cameras.md` in the checkout for more options.

### What to build next

The viewer contains an example agent loop. Extend its task logic, tool
definitions, or UI, or build your own application using the RUA SDK. Start by
reading arm state and fetching a camera frame; for motion, use the SDK's control
lease, preview targets, and check each move's outcome. See `docs/README.md`
for the Python, TypeScript, and Rust SDKs and `docs/write-your-own-loop.md` for
a worked example. Use an SDK version matching the running station.

You can also use a coding agent with the bundled RUA CLI: read
`cli/skills/rua-cli/SKILL.md` in the checkout and run
`uvx --from "hebbian-rua==$rua_version" hebbian-rua --help`. The Python terminal
example is documented in `examples/python/README.md`. Both can use the same
station and matching checkout.

[skill]: https://github.com/Hebbian-Robotics/rua-hackathon-skill/blob/main/rua-hackathon-setup/SKILL.md
[codex-skills]: https://developers.openai.com/codex/skills/
[claude-skills]: https://code.claude.com/docs/en/skills
[antigravity-skills]: https://antigravity.google/docs/skills?app=antigravity
[antigravity-cli-skills]: https://antigravity.google/docs/skills?tab=cli
