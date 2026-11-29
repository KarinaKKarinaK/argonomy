#!/usr/bin/env bash
# One-shot setup on a fresh laptop: both RUA viewers, rua_eval, and a .env for Gemini and LiveKit keys.
#
#   cd loops && ./setup.sh
#
# Makes:
#   ../rua-checkout   Hebbian RUA v0.1.11 + rua/argonomy.patch, built   (Argonomy viewer, :8794)
#   ./rua             Hebbian RUA at STOCK_COMMIT + patches/stock-viewer-csp.patch, built  (stock viewer, :8793)
#   ./rua_eval/.venv  uv environment for rua_eval
#   ./.env            from .env.example if missing (put Gemini and LiveKit keys in it)
#   ../HABIT-policy-training  submodule: pi0.5 + GR00T N1.6 training on HABIT (code only; train on a CUDA box)
# Safe to re-run: existing checkouts are reused and patches are not applied twice.
set -euo pipefail

HERE="$(cd "$(dirname "$0")" && pwd)"
REPO="$(cd "$HERE/.." && pwd)"
STOCK_COMMIT="84f219aa6cd8033a4a15bf177cb12044171fc0b6"  # "Pin examples to 0.1.11 and retry npm resolution (#169)"

for tool in git pnpm node uv curl lsof python3; do
  command -v "$tool" >/dev/null 2>&1 || { echo "Missing: $tool (see loops/CLAUDE.md)" >&2; exit 1; }
done

echo "== HABIT policy training (submodule)"
git -C "$REPO" submodule update --init HABIT-policy-training

echo "== Argonomy viewer (../rua-checkout)"
"$REPO/scripts/setup_rua.sh" "$REPO/rua-checkout"

echo "== Stock viewer (./rua)"
if [ ! -d "$HERE/rua/.git" ]; then
  git clone https://github.com/Hebbian-Robotics/rua.git "$HERE/rua"
fi
(
  cd "$HERE/rua"
  git checkout -q "$STOCK_COMMIT"
  patch="$HERE/patches/stock-viewer-csp.patch"
  if git apply --reverse --check "$patch" 2>/dev/null; then echo "CSP patch already applied"
  else git apply "$patch" && echo "CSP patch applied (img-src blob: for camera previews)"; fi
  pnpm install --frozen-lockfile
  pnpm build
)

echo "== rua_eval"
(cd "$HERE/rua_eval" && uv sync)

if [ ! -f "$HERE/.env" ] && [ ! -f "$REPO/.env" ]; then
  cp "$HERE/.env.example" "$HERE/.env"; chmod 600 "$HERE/.env"
  echo "Created loops/.env: paste your GEMINI_API_KEY into it."
fi

cat <<DONE

Ready. With the SO-101 and the wrist camera plugged in:
  ./loops.sh station        # RUA station on :8792 (wrist camera found by name)
  ./loops.sh viewer all     # stock :8793 + Argonomy :8794
  ./loops.sh ui             # studio: http://127.0.0.1:8790/
  ./loops.sh run harness "pick up the red cube"
No arm?  ./loops.sh sim  then  SIM=1 ./loops.sh run harness "..."
DONE
