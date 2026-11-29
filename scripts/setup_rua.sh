#!/bin/sh
# Clone Hebbian RUA at the release our patch was written against, apply Argonomy, build the viewer.
# Usage: scripts/setup_rua.sh [target directory]     default: ./rua-checkout
set -eu

here="$(cd "$(dirname "$0")/.." && pwd)"
version="v0.1.11"
patch="$here/rua/argonomy.patch"
target="${1:-$here/rua-checkout}"

for tool in git pnpm node; do
  command -v "$tool" >/dev/null 2>&1 || { echo "Missing: $tool" >&2; exit 1; }
done

if [ -d "$target/.git" ]; then
  echo "Using the existing checkout at $target"
else
  git clone --depth 1 --branch "$version" https://github.com/Hebbian-Robotics/rua.git "$target"
fi
cd "$target"

if git apply --reverse --check "$patch" 2>/dev/null; then
  echo "Argonomy patch is already applied"
else
  # Stops here, changing nothing, if the checkout is not the release the patch expects.
  git apply --check "$patch"
  git apply "$patch"
  echo "Argonomy patch applied"
fi

pnpm install --frozen-lockfile
pnpm build

cat <<DONE

Ready in $target

1. Station, with our arm plugged in (its calibration is in arm-configs/, see docs/ARM.md):
     uvx --from hebbian-rua==${version#v} rua serve --so101-config-directory $here/arm-configs
   No arm? A stand-in with no physics, for trying the interface only:
     uvx --from hebbian-rua==${version#v} rua serve --profile so101-sim-only-no-real-arm \\
       --no-physics-stand-in --local-only-no-remote-cameras --no-recording
2. Viewer, in a second terminal:
     cd $target && pnpm start:viewer
3. Open http://127.0.0.1:8793/viewer/ and scroll the right panel to "Talk to the robot".

Tests:  cd $target && pnpm test:viewer
DONE
