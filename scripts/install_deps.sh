#!/usr/bin/env bash
# Install build and runtime dependencies on Ubuntu 22.04.
# RUN THIS YOURSELF WITH SUDO:   sudo ./scripts/install_deps.sh
#
# Package lists come from:
#  - srsRAN_Project/README.md (Ubuntu 22.04) and docker/scripts/install_dependencies.sh
#  - srsRAN_4G/.github/workflows/ccpp.yml
#  - srsRAN docs, srsUE tutorial (libzmq3-dev, gnuradio)
set -euo pipefail

if [ "$(id -u)" -ne 0 ]; then
  echo "run with sudo" >&2
  exit 1
fi

apt-get update
DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends \
  cmake make gcc g++ pkg-config git curl ca-certificates \
  libfftw3-dev libmbedtls-dev libsctp-dev libyaml-cpp-dev libgtest-dev \
  libzmq3-dev \
  libboost-program-options-dev libboost-system-dev libconfig++-dev \
  libpcsclite-dev rapidjson-dev \
  gnuradio \
  iperf3 iproute2 iputils-ping \
  python3 python3-venv python3-pip

# Docker Engine + compose plugin: follow https://docs.docker.com/engine/install/ubuntu/
# (not installed here because it needs Docker's own apt repo). Then:
#   sudo usermod -aG docker "$SUDO_USER"   # log out/in afterwards
if ! command -v docker >/dev/null; then
  echo "NOTE: docker not found. Install Docker Engine + compose plugin (see comment above)."
fi

# SCTP is required by NGAP (gNB<->AMF) and E2AP (gNB<->RIC).
modprobe sctp || echo "WARNING: could not load the sctp kernel module"
echo "dependencies installed"
