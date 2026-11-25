# Setup

Commands are copied from the RUA docs (https://github.com/Hebbian-Robotics/rua) as of v0.1.7 on 2026-11-25. We have not run them yet. Fix this file as soon as something differs.

## Requirements
- macOS 14+ on Apple Silicon, or Ubuntu 24.04 x86-64. Windows only through WSL2, and hardware there is not validated upstream.
- Python 3.12+.
- A Gemini API key from AI Studio. `gemini-4-hydrogen` has a free tier. `gemini-4-carbon` needs billing.
- A LiveKit Cloud project (cloud.livekit.io) if you want phone cameras.

## Install
```sh
curl -LsSf https://astral.sh/uv/install.sh | sh
xcode-select --install
brew install ffmpeg livekit

git clone https://github.com/Hebbian-Robotics/rua.git && cd rua
cp .env.example .env   # fill GEMINI_API_KEY, LIVEKIT_URL, LIVEKIT_API_KEY, LIVEKIT_API_SECRET

uvx --from hebbian-rua==0.1.7 rua serve --help
cd examples/python && uv sync --locked && cd ../..
```

Viewer (needs the Node version in `.nvmrc` and pnpm):
```sh
pnpm install --frozen-lockfile
pnpm build
```

## Run in simulation (no arm needed)
```sh
uv run rua-dev setup
uv sync --project examples/mujoco_sim --locked

# terminal 1: station
uv run cargo run --locked -p hebbian-rua-server -- serve \
  --profile "$PWD/examples/mujoco_sim/profiles/single.toml" --work-directory /tmp/hebbian-station

# terminal 2: simulator
uv run --project examples/mujoco_sim --locked python examples/mujoco_sim/run.py \
  --socket-directory /tmp/hebbian-station

# terminal 3: agent
uv run --project examples/python --locked python examples/python/hello_robot.py
uv run --project examples/python --locked python examples/python/agent_quickstart.py \
  --provider gemini --model gemini-4-hydrogen --camera sim_overview "Wave hello"
```
The last command is adapted from the documented OpenAI one. If the Gemini import fails, run `uv add 'hebbian-rua[gemini]'`.

## Run with an arm
```sh
rua camera-devices
uvx --from hebbian-rua==0.1.7 rua serve --camera wrist=<device>
uv run hebbian-rua phone-invite overhead   # open the URL or QR on a phone
pnpm start:viewer                          # http://127.0.0.1:8793/viewer/
```
Calibration uses the `so101` CLI from https://github.com/Hebbian-Robotics/so101/releases .

## Known traps
- RUA changes daily. Stay on 0.1.7 unless we all upgrade together.
- Agent camera frames go through LiveKit. No internet means no phone cameras. Local fallback: `livekit-server --dev` or `rua serve --local-only-no-remote-cameras`.
- Open upstream issue #84: the station crashed on macOS about 5 minutes into a recording. Record short clips.
- The station owns the follower's serial port. LeRobot tools cannot use that port at the same time.
- Servos trip at 65 C or 80% load. Rest the arm between runs.
