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
#   ./loops.sh run claude-harness|codex-harness|claude-amp|codex-amp "task"   the same loops in a Claude Code
#                                          or Codex session (your CLI login, no API key; CLI_MODEL picks its model)
#   ./loops.sh stop viewer|station|sim|ui|all
#   ./loops.sh sim                         start RUA's no-physics stand-in arm (no hardware) on :8892
#   SIM=1 ./loops.sh run harness "task"    dry-run any loop against the stand-in instead of the real arm
#
# Two arms and a person (HABIT-style; rua_eval/rua_eval/shared_space.py):
#   ./loops.sh sim2                        two stand-in arms (left, right) on :8893
#   SIM=2 HUMAN_ROLE=supervisor ./loops.sh run harness "put the cup where I point"
#   ./loops.sh profile2 <left-serial> <right-serial>   write profiles/so101-two-arms.toml for two real arms
#   PROFILE=profiles/so101-two-arms.toml CAMERAS="left_wrist=USB HD Camera;right_wrist=USB HD Camera#2;front=<name>" ./loops.sh station
#   ./loops.sh phone exo                   invite a phone camera (needs LiveKit Cloud); its feed is phone_exo
#   PHONES=exo HUMAN_ROLE=collaborator ./loops.sh run harness "task"   the agent also sees phone_exo
#
# Settings (environment): GEMINI_MODEL (gemini-4-neon), CLI_MODEL (Claude Code/Codex model; default: the CLI's),
# MAX_TURNS (30; tool calls for the CLI loops), MAX_SECONDS (600),
# START (current: no reset move; or 5 joint angles in radians),
# WRIST_CAMERA_NAME ("USB HD Camera", looked up at each start) or WRIST_CAMERA (a device number),
# CAMERAS ("name=<camera name, name#2 for the second of that name, or device number>;...",
#   default "wrist=$WRIST_CAMERA_NAME"), PROFILE (station profile; default: the registered arm),
# ARMS (default: every arm the station serves), HUMAN_ROLE (collaborator|coworker|supervisor),
# GUARD (1/0: stop the arms while a person is near; default on for coworker), GUARD_CAMERA, GUARD_MODEL,
# LIVEKIT (1/0; default 1 when LIVEKIT_URL is in the environment or .env, or `lk cloud auth` was run:
#   the station then streams through LiveKit, which phone cameras need), PHONES (phone labels, comma-separated).
# CAMERA (one camera name: wrist, left_wrist, phone_<label>...) narrows a run to that single camera.
set -euo pipefail

HERE="$(cd "$(dirname "$0")" && pwd)"
STATE="$HERE/.loops"
SIM_URL="http://127.0.0.1:8892"
SIM2_URL="http://127.0.0.1:8893"
case "${SIM:-0}" in
  1) STATION_URL="$SIM_URL" ;;
  2) STATION_URL="$SIM2_URL" ;;
  *) STATION_URL="http://127.0.0.1:8792" ;;
esac
RUA_VERSION="0.1.11"
mkdir -p "$STATE"

viewer_dir() {
  case "$1" in
    stock) echo "${STOCK_RUA:-$HERE/rua}" ;;
    argonomy)  # repo clone: ../rua-checkout (scripts/setup_rua.sh); Desktop: the clone's checkout
      if [ -n "${ARGONOMY_RUA:-}" ]; then echo "$ARGONOMY_RUA"
      elif [ -d "$HERE/../rua-checkout" ]; then echo "$HERE/../rua-checkout"
      else echo "$HERE/robotics-hackathon-singapore/rua-checkout"; fi ;;
    *) echo "" ;;
  esac
}
agent_for() {
  case "$1" in
    amp) echo gemini_amp ;;          # *_amp on Gemini: code as policy + harness rules
    harness) echo gemini_harness ;;  # *_harness on Gemini: effort high, no early give-up, nudges
    # The same two loops in a CLI session (rua_eval/agents/harness.py, code.py): the CLI owns the
    # model calls, the robot tools reach it over MCP, nudges resume the same session.
    claude-harness) echo claude_code_harness ;;
    codex-harness) echo codex_harness ;;
    claude-amp) echo claude_code_amp ;;
    codex-amp) echo codex_amp ;;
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
    print(", ".join(a["arm"] + ": " + a["mode"] for a in json.load(sys.stdin)["arms"]))
except Exception:
    print("no arm feedback yet")'
}

station_arms() {  # the station's arm names, comma-separated
  curl -s -m 2 "$STATION_URL/state" | python3 -c '
import json, sys
try:
    print(",".join(a["arm"] for a in json.load(sys.stdin)["arms"]))
except Exception:
    print("")'
}

livekit_on() {  # phone cameras need the station on LiveKit Cloud, not --local-only-no-remote-cameras
  case "${LIVEKIT:-auto}" in
    1) return 0 ;;
    0) return 1 ;;
  esac
  [ -n "${LIVEKIT_URL:-}" ] && return 0
  grep -qs '^LIVEKIT_URL=' "$HERE/.env" "$HERE/../.env" && return 0
  [ -f "$HOME/.livekit/cli-config.yaml" ]
}

camera_specs() {  # CAMERAS as name=value lines
  printf '%s\n' "${CAMERAS:-wrist=${WRIST_CAMERA:-${WRIST_CAMERA_NAME:-USB HD Camera}}}" | tr ';' '\n' | sed '/^ *$/d'
}

camera_flags() {  # --camera, name=device lines for CAMERAS; macOS renumbers cameras, so look names up
  local devices; devices="$(uvx --from "hebbian-rua==$RUA_VERSION" rua camera-devices 2>/dev/null || echo '[]')"
  camera_specs | DEVICES="$devices" python3 -c '
import json, os, sys
devices = json.loads(os.environ["DEVICES"])
for line in sys.stdin:
    name, _, value = line.strip().partition("=")
    if value.isdigit():
        print(f"--camera\n{name}={value}"); continue
    label, _, nth = value.partition("#")
    matches = [d["device"] for d in devices if d["name"] == label]
    index = int(nth or 1) - 1
    if index >= len(matches):
        sys.exit(f"no camera named {value!r} for {name}; is it plugged in? Cameras: " + ", ".join(d["name"] for d in devices))
    print(f"--camera\n{name}={matches[index]}")'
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
  local name camera
  while IFS= read -r name; do
    name="${name%%=*}"; camera="no frames (check the USB cable and CAMERAS; the station retries by itself)"
    for _ in 1 2 3 4 5 6; do up "$STATION_URL/cameras/$name" && { camera="frames OK"; break; }; sleep 1; done
    echo "camera $name: $camera"
  done <<<"$(camera_specs)"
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
  # macOS renumbers cameras between starts, so find each camera by name each time.
  local flags=() line listing
  if listing="$(camera_flags)"; then
    while IFS= read -r line; do [ -n "$line" ] && flags+=("$line"); done <<<"$listing"
  elif livekit_on; then
    echo "starting with phone cameras only" >&2
    flags=(--camera "wrist=none")
  else
    exit 1
  fi
  [ "${#flags[@]}" -gt 0 ] || { echo "no cameras resolved (CAMERAS)" >&2; exit 1; }
  if [ -n "${PROFILE:-}" ]; then
    [ -f "$PROFILE" ] || { echo "no profile at $PROFILE (./loops.sh profile2 makes a two-arm one)" >&2; exit 1; }
    flags+=(--profile "$(cd "$(dirname "$PROFILE")" && pwd)/$(basename "$PROFILE")")
  fi
  if livekit_on; then
    echo "cameras stream through LiveKit (phone cameras: ./loops.sh phone <label>)"
  else
    flags+=(--local-only-no-remote-cameras)
    echo "local cameras only (no LiveKit settings found; phone cameras need LIVEKIT_URL etc. in .env)"
  fi
  echo "starting the station (${flags[*]}), log: $STATE/station.log"
  # station_env.py passes the LIVEKIT_* settings from .env to the station.
  (cd "$(viewer_dir stock)" && nohup python3 -I "$HERE/station_env.py" uvx --from "hebbian-rua==$RUA_VERSION" rua serve \
     --no-recording "${flags[@]}" >"$STATE/station.log" 2>&1 &)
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
  # Gemini loops take GEMINI_MODEL; Claude Code and Codex loops take CLI_MODEL or the CLI's own default.
  local model="${GEMINI_MODEL:-gemini-4-neon}" model_flags
  case "$agent" in
    claude_code*|codex*)
      model="${CLI_MODEL:-}"
      [[ -z "$model" || "$model" =~ ^[A-Za-z0-9._:-]{1,80}$ ]] || { echo "invalid CLI_MODEL: $model" >&2; exit 2; }
      command -v "${agent%%_*}" >/dev/null || { echo "${agent%%_*} CLI not found on PATH" >&2; exit 1; } ;;
  esac
  model_flags=(); [ -n "$model" ] && model_flags=(--model "$model")
  local start_command=station
  case "${SIM:-0}" in 1) start_command=sim ;; 2) start_command=sim2 ;; esac
  up "$STATION_URL/state" || { echo "station is down: run $0 $start_command" >&2; exit 1; }
  if [ "$(viewer_run_state)" = "running" ]; then
    echo "a viewer agent run is going; stop it first (both would drive the arm)" >&2; exit 1
  fi
  local cameras=() name
  if [ -n "${CAMERA:-}" ]; then
    [[ "$CAMERA" =~ ^[a-z0-9_]{1,40}$ ]] || { echo "invalid camera name: $CAMERA" >&2; exit 2; }
  fi
  if [ "${SIM:-0}" != 0 ]; then
    local camera="${CAMERA:-none}"
    [ "$camera" = wrist ] && camera=none
    cameras=(--camera "$camera"); echo "SIM=${SIM}: the no-physics stand-in, camera $camera, no hardware"
  elif [ -n "${CAMERA:-}" ]; then
    cameras=(--camera "$CAMERA")
  else
    while IFS= read -r name; do cameras+=(--camera "${name%%=*}"); done <<<"$(camera_specs)"
    local phone
    for phone in $(printf '%s' "${PHONES:-}" | tr ',' ' '); do cameras+=(--camera "phone_$phone"); done
  fi
  local arms="${ARMS:-$(station_arms)}"
  [ -n "$arms" ] || arms=arm
  local person=()
  [ -n "${HUMAN_ROLE:-}" ] && person+=(--human-role "$HUMAN_ROLE")
  case "${GUARD:-}" in 1) person+=(--guard) ;; 0) person+=(--no-guard) ;; esac
  echo "agent: $agent  model: ${model:-CLI default}  start: ${START:-current}  arms: $arms  person: ${HUMAN_ROLE:-none}  $(arm_line)"
  [ "${SIM:-0}" != 0 ] || echo "In the viewer, leave Manual mode (disable the arm there) so rua_eval can take control."
  # Let the studio show this run however it was started: its settings in run.json (pid = this
  # process, which becomes uv's), its output copied to run.log. LOOPS_RUN_INPUT names a FIFO
  # feeding this run's stdin, so the studio can answer its prompts too.
  mkdir -p "$STATE"
  STATE_DIR="$STATE" RUN_PID=$$ RUN_LOOP="$name" RUN_AGENT="$agent" RUN_TASK="$task" \
    RUN_ARMS="$arms" RUN_CAMERAS="${cameras[*]}" RUN_MODEL="$model" python3 -c '
import json, os, time
e = os.environ
info = {"pid": int(e["RUN_PID"]), "loop": e["RUN_LOOP"], "agent": e["RUN_AGENT"], "task": e["RUN_TASK"],
        "model": e.get("RUN_MODEL") or "default", "sim": e.get("SIM", "0") != "0",
        "arms": e["RUN_ARMS"], "cameras": e["RUN_CAMERAS"].replace("--camera ", "").split(),
        "extra_cameras": e.get("EXTRA_CAMERAS", ""), "human_role": e.get("HUMAN_ROLE", ""),
        "max_turns": int(e.get("MAX_TURNS") or 30), "max_seconds": int(e.get("MAX_SECONDS") or 600),
        "input": e.get("LOOPS_RUN_INPUT", ""), "started": time.time()}
with open(os.path.join(e["STATE_DIR"], "run.json"), "w") as f:
    json.dump(info, f)
' || echo "(could not write $STATE/run.json; the studio will not show this run)" >&2
  exec > >(tee "$STATE/run.log") 2>&1
  cd "$HERE/rua_eval"
  exec uv run python -m rua_eval run --backend real --agent "$agent" \
    ${model_flags[@]+"${model_flags[@]}"} --instruction "$task" \
    --start-joints "${START:-current}" --arm "$arms" "${cameras[@]}" ${person[@]+"${person[@]}"} \
    --server "$STATION_URL" --seeds 0 \
    --max-turns "${MAX_TURNS:-30}" --max-seconds "${MAX_SECONDS:-600}" "$@"
}

cmd_sim() {
  if up "$SIM_URL/state"; then echo "stand-in arm already up on $SIM_URL"; return; fi
  local media=(--local-only-no-remote-cameras) how="local cameras only"
  if livekit_on; then media=(); how="with LiveKit, so phone cameras work"; fi
  echo "starting RUA's no-physics stand-in arm ($how; no hardware), log: $STATE/sim-station.log"
  (cd "$(viewer_dir stock)" && nohup python3 -I "$HERE/station_env.py" uvx --from "hebbian-rua==$RUA_VERSION" rua serve \
     --profile so101-sim-only-no-real-arm --no-physics-stand-in ${media[@]+"${media[@]}"} \
     --no-recording --camera wrist=none --http-address 127.0.0.1:8892 --media-address 127.0.0.1:8881 \
     >"$STATE/sim-station.log" 2>&1 &)
  wait_for "$SIM_URL/state" 60 "stand-in station"
  echo "stand-in arm up on $SIM_URL; run loops against it with SIM=1"
}

cmd_sim2() {
  if up "$SIM2_URL/state"; then echo "two-arm stand-in already up on $SIM2_URL"; return; fi
  echo "starting two no-physics stand-in arms (left, right; no hardware), log: $STATE/sim2-station.log"
  (cd "$(viewer_dir stock)" && nohup uvx --from "hebbian-rua==$RUA_VERSION" rua serve \
     --profile "$HERE/profiles/so101-two-arms-stand-in.toml" --no-physics-stand-in \
     --local-only-no-remote-cameras --no-recording --http-address 127.0.0.1:8893 \
     --media-address 127.0.0.1:8883 >"$STATE/sim2-station.log" 2>&1 &)
  wait_for "$SIM2_URL/state" 60 "two-arm stand-in station"
  echo "two stand-in arms up on $SIM2_URL; run loops against them with SIM=2"
}

cmd_phone() {  # a one-hour invite for a phone camera; open the URL on the phone and Start streaming
  local label="${1:-}"
  [[ "$label" =~ ^[a-z0-9_]{1,34}$ ]] || { echo "usage: $0 phone <label>  (lowercase letters, digits, _; the feed is phone_<label>)" >&2; exit 2; }
  up "$STATION_URL/state" || { echo "station is down: run $0 station (with LiveKit settings)" >&2; exit 1; }
  local answer
  answer="$(curl -s -m 10 "$STATION_URL/media/phone-invites" --json "{\"label\":\"$label\"}")" || true
  printf '%s' "$answer" | python3 -c '
import json, sys
text = sys.stdin.read()
try:
    url = json.loads(text)["url"]
except Exception:
    sys.exit("the station refused the invite (phone cameras need the station on LiveKit Cloud): " + text[:300])
print("Open on the phone (valid about an hour), allow the camera, then Start streaming:\n  " + url)'
  echo "Feed: phone_$label. Use it in runs with PHONES=$label (it also becomes the guard camera)."
}

cmd_profile2() {
  [ $# -eq 2 ] || { echo "usage: $0 profile2 <left USB serial> <right USB serial>" >&2; exit 2; }
  uv run --no-project --python 3.12 python "$HERE/profiles/two_arms_profile.py" "$1" "$2" "$HERE/profiles/so101-two-arms.toml"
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
    sim2) stop_port 8893; stop_port 8883; echo "two-arm stand-in stopped" ;;
    ui) stop_port 8790; echo "UI stopped" ;;
    all) cmd_stop viewer; cmd_stop station; cmd_stop sim; cmd_stop sim2 ;;
    *) echo "usage: $0 stop viewer|station|sim|sim2|ui|all" >&2; exit 2 ;;
  esac
}

case "${1:-status}" in
  status) cmd_status ;;
  station) cmd_station ;;
  viewer) shift; cmd_viewer "$@" ;;
  run) shift; cmd_run "$@" ;;
  stop) shift; cmd_stop "$@" ;;
  sim) cmd_sim ;;
  sim2) cmd_sim2 ;;
  profile2) shift; cmd_profile2 "$@" ;;
  phone) shift; cmd_phone "$@" ;;
  ui) cmd_ui ;;
  *) sed -n '2,/^set -euo/p' "$0" | sed '$d'; exit 2 ;;
esac
