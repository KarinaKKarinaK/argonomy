#!/usr/bin/env bash
# Swap between agent loops on the real SO-101.
#
#   ./loops.sh ui                          the studio, one address for everything: http://127.0.0.1:8790/
#                                          (/viewer/ is RUA's own viewer with a Stock|Argonomy switch)
#   ./loops.sh status                      what is running, arm mode, camera
#   ./loops.sh station                     start the RUA station (wrist camera) if it is not running
#   ./loops.sh viewer [stock|argonomy|all] start viewers side by side (stock :8793, argonomy :8794)
#   ./loops.sh run amp|harness|embo|react "task" [rua_eval options...]
#   ./loops.sh run <any rua_eval agent> "task" [options...]
#   ./loops.sh stop viewer|station|sim|ui|all
#   ./loops.sh sim                         start RUA's no-physics stand-in arm (no hardware) on :8892
#   SIM=1 ./loops.sh run harness "task"    dry-run any loop against the stand-in instead of the real arm
#
# Settings (environment): GEMINI_MODEL (gemini-4-neon), MAX_TURNS (30), MAX_SECONDS (600),
# START (current: no reset move; or 5 joint angles in radians),
# WRIST_CAMERA_NAME ("USB HD Camera", looked up at each start) or WRIST_CAMERA (a device number).
# CAMERA (wrist or a phone_<label> feed) selects the camera for rua_eval runs.
set -euo pipefail

HERE="$(cd "$(dirname "$0")" && pwd)"
STATE="$HERE/.loops"
SIM_URL="http://127.0.0.1:8892"
if [ "${SIM:-0}" = 1 ]; then STATION_URL="$SIM_URL"; else STATION_URL="http://127.0.0.1:8792"; fi
RUA_VERSION="0.1.11"
mkdir -p "$STATE"

viewer_dir() {
  case "$1" in
    stock) echo "${STOCK_RUA:-$HERE/rua}" ;;                 # made by ./setup.sh
    argonomy) echo "${ARGONOMY_RUA:-$HERE/../rua-checkout}" ;;  # made by scripts/setup_rua.sh
    *) echo "" ;;
  esac
}
agent_for() {
  case "$1" in
    amp) echo gemini_amp ;;          # *_amp on Gemini: code as policy + harness rules
    harness) echo gemini_harness ;;  # *_harness on Gemini: effort high, no early give-up, nudges
    *) echo "$1" ;;                  # embo, react, or any rua_eval agent name
  esac
}

port_pids() { lsof -ti "tcp:$1" -sTCP:LISTEN 2>/dev/null || true; }
up() { curl -s -m 2 -o /dev/null -f "$1"; }

stop_port() {
  local pids; pids="$(port_pids "$1")"
  [ -z "$pids" ] && return 0
  kill $pids 2>/dev/null || true
  for _ in $(seq 1 20); do [ -z "$(port_pids "$1")" ] && return 0; sleep 0.25; done
  kill -9 $(port_pids "$1") 2>/dev/null || true
}

wait_for() {  # url, seconds, label
  for _ in $(seq 1 "$2"); do up "$1" && return 0; sleep 1; done
  echo "$3 did not come up; see its log in $STATE/" >&2; return 1
}

arm_line() {
  curl -s -m 2 "$STATION_URL/state" | python3 -c '
import json, sys
try:
    a = json.load(sys.stdin)["arms"][0]
    print(a["arm"] + ": " + a["mode"])
except Exception:
    print("no arm feedback yet")'
}

viewer_run_state() {  # "running" if either viewer has an agent run going
  local url
  for url in ${VIEWER_URL:-http://127.0.0.1:8793 http://127.0.0.1:8794}; do
    [ "$(viewer_run_state_one "$url")" = running ] && { echo running; return; }
  done
  echo idle
}

viewer_run_state_one() {
  curl -s -m 2 "$1/api/runs/current" 2>/dev/null | python3 -c '
import json, sys
try:
    print((json.load(sys.stdin).get("phase") or {}).get("state", "none"))
except Exception:
    print("none")'
}

cmd_status() {
  if up "$STATION_URL/state"; then echo "station: up ($STATION_URL), $(arm_line)"; else echo "station: down"; fi
  # The station restarts a stalled capture by itself within seconds, so retry before reporting.
  local camera="no frames (check the USB cable; the station retries by itself)"
  for _ in 1 2 3 4 5 6; do up "$STATION_URL/cameras/wrist" && { camera="frames OK"; break; }; sleep 1; done
  echo "wrist camera: $camera"
  local which port
  for which in stock argonomy; do
    port="$(viewer_port "$which")"
    if up "http://127.0.0.1:$port/api/health"; then
      echo "viewer $which: up on :$port (run: $(VIEWER_URL="http://127.0.0.1:$port" viewer_run_state))"
    else echo "viewer $which: down"; fi
  done
  if up "http://127.0.0.1:8790/loops/api/status"; then echo "studio: http://127.0.0.1:8790/"; else echo "studio: down (./loops.sh ui)"; fi
}

cmd_station() {
  if up "$STATION_URL/state"; then echo "station already up: $(arm_line)"; return; fi
  # macOS renumbers cameras between starts, so find the wrist camera by name each time.
  local device="${WRIST_CAMERA:-}"
  if [ -z "$device" ]; then
    device="$(uvx --from "hebbian-rua==$RUA_VERSION" rua camera-devices 2>/dev/null | python3 -c '
import json, os, sys
name = os.environ.get("WRIST_CAMERA_NAME", "USB HD Camera")
try:
    print(next((d["device"] for d in json.load(sys.stdin) if d["name"] == name), ""))
except (ValueError, KeyError, TypeError):
    print("")')"
    if [ -z "$device" ]; then
      echo "no wrist camera named '${WRIST_CAMERA_NAME:-USB HD Camera}'; starting with phone cameras only" >&2
      device=none
    fi
  fi
  echo "starting the station (wrist camera = device $device), log: $STATE/station.log"
  (cd "$(viewer_dir stock)" && nohup python3 -I "$HERE/station_env.py" uvx --from "hebbian-rua==$RUA_VERSION" rua serve \
     --no-recording --camera "wrist=$device" >"$STATE/station.log" 2>&1 &)
  wait_for "$STATION_URL/state" 60 station
  echo "station up: $(arm_line)"
}

viewer_port() { case "$1" in stock) echo 8793 ;; argonomy) echo 8794 ;; *) echo "" ;; esac; }

start_viewer() {  # one viewer on its own port; both can run at once behind the UI on :8790
  local which="$1" dir port
  dir="$(viewer_dir "$which")"; port="$(viewer_port "$which")"
  [ -d "$dir/dist/viewer" ] || { echo "$which viewer is not built ($dir/dist/viewer missing)" >&2; return 1; }
  if up "http://127.0.0.1:$port/api/health"; then echo "$which viewer already up on :$port"; return; fi
  echo "starting the $which viewer on :$port, log: $STATE/viewer-$which.log"
  (cd "$dir" && AGENT_PORT="$port" AGENT_ALLOWED_ORIGINS="http://127.0.0.1:8790,http://127.0.0.1:$port" \
     nohup pnpm start:viewer >"$STATE/viewer-$which.log" 2>&1 &)
  wait_for "http://127.0.0.1:$port/api/health" 60 "$which viewer"
}

cmd_viewer() {
  case "${1:-all}" in
    stock|argonomy) start_viewer "$1" ;;
    all) start_viewer stock; start_viewer argonomy ;;
    *) echo "usage: $0 viewer [stock|argonomy|all]" >&2; exit 2 ;;
  esac
  echo "open http://127.0.0.1:8790/viewer/ (./loops.sh ui) and switch viewers at the top right"
}

cmd_run() {
  local name="${1:-}" task="${2:-}"
  [ -n "$name" ] && [ -n "$task" ] || {
    echo "usage: $0 run amp|harness|embo|react|<rua_eval agent> \"task\" [options]" >&2; exit 2; }
  shift 2
  local agent; agent="$(agent_for "$name")"
  up "$STATION_URL/state" || { echo "station is down: run $0 $([ "${SIM:-0}" = 1 ] && echo sim || echo station)" >&2; exit 1; }
  if [ "$(viewer_run_state)" = "running" ]; then
    echo "a viewer agent run is going; stop it first (both would drive the arm)" >&2; exit 1
  fi
  local camera="${CAMERA:-wrist}"
  [[ "$camera" =~ ^[a-z0-9_]{1,40}$ ]] || { echo "invalid camera name: $camera" >&2; exit 2; }
  if [ "${SIM:-0}" = 1 ]; then
    [ "$camera" = wrist ] && camera=none
    echo "SIM=1: the no-physics stand-in arm, camera $camera, no hardware"
  fi
  echo "agent: $agent  model: ${GEMINI_MODEL:-gemini-4-neon}  start: ${START:-current}  $(arm_line)"
  [ "${SIM:-0}" = 1 ] || echo "In the viewer, leave Manual mode (disable the arm there) so rua_eval can take control."
  cd "$HERE/rua_eval"
  exec uv run python -m rua_eval run --backend real --agent "$agent" \
    --model "${GEMINI_MODEL:-gemini-4-neon}" --instruction "$task" \
    --start-joints "${START:-current}" --arm arm --camera "$camera" --server "$STATION_URL" --seeds 0 \
    --max-turns "${MAX_TURNS:-30}" --max-seconds "${MAX_SECONDS:-600}" "$@"
}

cmd_sim() {
  if up "$SIM_URL/state"; then echo "stand-in arm already up on $SIM_URL"; return; fi
  echo "starting RUA's no-physics stand-in arm with LiveKit (no hardware), log: $STATE/sim-station.log"
  (cd "$(viewer_dir stock)" && nohup python3 -I "$HERE/station_env.py" uvx --from "hebbian-rua==$RUA_VERSION" rua serve \
     --profile so101-sim-only-no-real-arm --no-physics-stand-in \
     --no-recording --camera wrist=none --http-address 127.0.0.1:8892 --media-address 127.0.0.1:8881 \
     >"$STATE/sim-station.log" 2>&1 &)
  wait_for "$SIM_URL/state" 60 "stand-in station"
  echo "stand-in arm up on $SIM_URL; run loops against it with SIM=1"
}

cmd_ui() {
  if up "http://127.0.0.1:8790/loops/api/status"; then echo "UI already up: http://127.0.0.1:8790/"; return; fi
  (cd "$HERE" && nohup uv run --no-project python -I "$HERE/loops_ui.py" >"$STATE/ui.log" 2>&1 &)
  wait_for "http://127.0.0.1:8790/loops/api/status" 30 "loops UI"
  echo "Studio: http://127.0.0.1:8790/  (RUA viewers with an in-page switch: /viewer/)"
}

cmd_stop() {
  case "${1:-all}" in
    viewer) stop_port 8793; stop_port 8794; rm -f "$STATE/viewer"; echo "viewers stopped" ;;
    station) stop_port 8792; stop_port 8781; echo "station stopped" ;;
    sim) stop_port 8892; stop_port 8881; echo "stand-in station stopped" ;;
    ui) stop_port 8790; echo "UI stopped" ;;
    all) cmd_stop viewer; cmd_stop station; cmd_stop sim ;;
    *) echo "usage: $0 stop viewer|station|all" >&2; exit 2 ;;
  esac
}

case "${1:-status}" in
  status) cmd_status ;;
  station) cmd_station ;;
  viewer) shift; cmd_viewer "$@" ;;
  run) shift; cmd_run "$@" ;;
  stop) shift; cmd_stop "$@" ;;
  sim) cmd_sim ;;
  ui) cmd_ui ;;
  *) sed -n '2,18p' "$0"; exit 2 ;;
esac
