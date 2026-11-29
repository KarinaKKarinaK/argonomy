#!/bin/sh
# Start a RUA station for our 7.4 V follower arm (serial 5C93149043).
# RUA 0.1.11 ships a 10 to 13 V supply window for 12 V motors and refuses this arm. This script
# runs the same station with arm-configs/profiles-7v4, where only that window is changed (6 to 8 V).
# Usage: scripts/station_7v4.sh [extra rua serve options, e.g. --local-only-no-remote-cameras]
#        DRY=1 scripts/station_7v4.sh    print the command without starting anything
set -eu

here="$(cd "$(dirname "$0")/.." && pwd)"
version="0.1.11"
home="${RUA_7V4_HOME:-$here/.station-7v4}"

# The station looks for robot model files in ../robots beside the profile directory.
share="$(uvx --from "hebbian-rua==$version" python -c 'import sys; print(sys.prefix)')/share/hebbian-rua"
[ -d "$share/robots" ] || { echo "Cannot find RUA's robot files at $share/robots" >&2; exit 1; }

mkdir -p "$home"
rm -rf "$home/robots" "$home/profiles"
cp -R "$share/robots" "$home/robots"
cp -R "$here/arm-configs/profiles-7v4" "$home/profiles"

set -- uvx --from "hebbian-rua==$version" rua serve \
  --so101-config-directory "$here/arm-configs" \
  --profile-directory "$home/profiles" "$@"
if [ "${DRY:-0}" = 1 ]; then echo "$@"; exit 0; fi
exec "$@"
