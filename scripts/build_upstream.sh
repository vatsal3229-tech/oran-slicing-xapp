#!/usr/bin/env bash
# Build srsRAN Project (gNB) and srsRAN 4G (srsUE) with ZeroMQ. No sudo needed.
# Binaries stay in the build folders; nothing is installed system-wide.
#
# Flags:
#  srsRAN_Project: -DENABLE_EXPORT=ON -DENABLE_ZEROMQ=ON  (srsRAN_Project/README.md, ZMQ section)
#  srsRAN_4G:      ENABLE_ZEROMQ defaults to ON and is used if libzmq is found (CMakeLists.txt:65,235)
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
UP="$ROOT/upstream"
JOBS="${JOBS:-$(nproc)}"

build() {
  local src="$1"; shift
  echo "== building $src with $* (jobs=$JOBS)"
  mkdir -p "$UP/$src/build"
  ( cd "$UP/$src/build" && cmake .. "$@" | tee cmake.log && make -j "$JOBS" )
  if ! grep -qi "zeromq" "$UP/$src/build/cmake.log"; then
    echo "WARNING: no ZeroMQ line in $src cmake output. Is libzmq3-dev installed?" >&2
  fi
}

build srsRAN_Project -DENABLE_EXPORT=ON -DENABLE_ZEROMQ=ON -DCMAKE_BUILD_TYPE=Release
build srsRAN_4G -DCMAKE_BUILD_TYPE=Release

ls -l "$UP/srsRAN_Project/build/apps/gnb/gnb" "$UP/srsRAN_4G/build/srsue/src/srsue"
echo "build done"
