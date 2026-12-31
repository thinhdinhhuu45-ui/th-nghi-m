#!/usr/bin/env bash
# Reproducible build for the two v6 single-file Windows deliverables.
set -euo pipefail
V6_DIR=$(cd "$(dirname "$0")" && pwd)
FW_DIR=$(cd "$V6_DIR/.." && pwd)
PYTHON=${PYTHON:-"$FW_DIR/.venv/bin/python"}
BUILD="$V6_DIR/build"
mkdir -p "$BUILD"
COMMON=(
  -target x86_64-windows-gnu -O2 -s
  "$V6_DIR/src/fishfight_v6.c"
  "$V6_DIR/src/vision_v6.c"
  "$V6_DIR/src/agent_locked_port.c"
  -lgdi32 -luser32 -lwinmm -ldwmapi
)
"$PYTHON" -m ziglang cc "${COMMON[@]}" -DV6_PRACTICAL=0 -o "$BUILD/FishFight_Bot_v6_MAX.exe"
"$PYTHON" -m ziglang cc "${COMMON[@]}" -DV6_PRACTICAL=1 -o "$BUILD/FishFight_Bot_v6.exe"
# Native Linux harnesses are useful for the locked simulation and image parity
# checks; they are not the delivered Windows programs.
${CC:-gcc} -std=gnu99 -O2 -DFF_TEST "$V6_DIR/src/agent_locked_port.c" -o "$BUILD/fftest_locked_port" -lm
${CC:-gcc} -std=gnu99 -O2 -Wno-unused-function "$V6_DIR/src/vision_v6_test.c" -o "$BUILD/vision_v6_test" -lm
${CC:-gcc} -std=gnu99 -O2 -Wno-unused-function "$V6_DIR/src/vision_api_test.c" -o "$BUILD/vision_v6_test_api" -lm
${CC:-gcc} -std=gnu99 -O2 "$V6_DIR/src/agent_api_test.c" -o "$BUILD/agent_api_test" -lm
sha256sum "$BUILD/FishFight_Bot_v6_MAX.exe" "$BUILD/FishFight_Bot_v6.exe" > "$BUILD/SHA256SUMS_v6_build.txt"
printf 'Built %s and %s\n' "$BUILD/FishFight_Bot_v6_MAX.exe" "$BUILD/FishFight_Bot_v6.exe"
