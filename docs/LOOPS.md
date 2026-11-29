# Loops workbench

Moved here from the README, text unchanged.

`loops/` is a workbench for comparing agent loops on the same arm. It runs beside the Argonomy viewer.

| Part | What it is |
|------|-----------|
| `loops/loops.sh` | One command for everything: `station`, `sim`, `viewer [stock|argonomy|all]`, `ui`, `run <loop> "task"`, `status`, `stop` |
| `loops/loops_ui.py`, `loops_studio.html` | The studio on http://127.0.0.1:8790/. Settings, camera and arm, and a prompt box. Its `/viewer/` page is RUA's viewer with a switch between the stock viewer and the Argonomy one. |
| `loops/rua_eval/` | Agent architectures in Python (`react`, `harness`, `amp`, `embo` and others), run on the same RUA tools and the same budget. On simulated tasks it scores from the simulator's physics, not from the agent's own report. |
| `loops/setup.sh` | Builds both viewers, syncs `rua_eval`, creates `loops/.env` |

```sh
cd loops && ./setup.sh                 # then put GEMINI_API_KEY in loops/.env, never commit it
./loops.sh station && ./loops.sh viewer all && ./loops.sh ui
./loops.sh run harness "Describe what you can observe. Keep the arm still."
SIM=1 ./loops.sh run react "task"      # dry run on RUA's no-physics stand-in arm
cd rua_eval && uv run pytest           # its own tests, with a fake model
```
Ports: station 8792, stand-in arm 8892, stock viewer 8793, Argonomy viewer 8794, studio 8790. Do not run a `loops.sh run` while a viewer run is active: both would drive the arm.

`loops.sh station` was written for a 12 V arm from Hebbian's registry. For our own 7.4 V follower arm, start the station with `scripts/station_7v4.sh` first, then use the rest of `loops.sh` as usual. See [ARM.md](ARM.md).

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

For a faster phone stream, use the [public phone camera page](https://quanghpv.github.io/loops-phone-camera/).
Its source is in [QuangHPV/loops-phone-camera](https://github.com/QuangHPV/loops-phone-camera),
based on Hebbian's full phone client. It keeps the camera, lens, zoom, and
orientation controls and targets 720p at 30 fps. Actual frame rate and latency
depend on the phone and network.
Set `HEBBIAN_PHONE_PAGE_URL` to that URL in the private `loops/.env`, restart
the RUA station or stand-in, and create a new invite. The station generates
the QR code for the selected page. Keep the invite private: its
URL fragment contains a one-hour LiveKit publishing token.
