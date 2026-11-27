#!/usr/bin/env bash
# Clone the upstream projects at the commits pinned in VERSIONS.md.
# No sudo needed. Upstream code lives in ./upstream and is never committed.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
UP="$ROOT/upstream"
mkdir -p "$UP"

# name | url | ref (tag or branch) | expected commit
REPOS=(
  "srsRAN_Project|https://github.com/srsran/srsRAN_Project.git|release_25_10|d2f4b70dda8e2c557d5b05a0ac5f92dbddda19bc"
  "srsRAN_4G|https://github.com/srsran/srsRAN_4G.git|master|cc8f48a78464c4f1ac70201073279296caa827fd"
  "oran-sc-ric|https://github.com/srsran/oran-sc-ric.git|main|621ade26251f69a4ad079ba98bb708d8e5aeeb98"
)

for entry in "${REPOS[@]}"; do
  IFS='|' read -r name url ref commit <<<"$entry"
  dest="$UP/$name"
  if [ ! -d "$dest/.git" ]; then
    echo "== cloning $name"
    git clone --filter=blob:none "$url" "$dest"
  fi
  echo "== $name -> $commit ($ref)"
  git -C "$dest" fetch --quiet origin "$ref" || true
  git -C "$dest" -c advice.detachedHead=false checkout --quiet "$commit"
  actual="$(git -C "$dest" rev-parse HEAD)"
  if [ "$actual" != "$commit" ]; then
    echo "ERROR: $name is at $actual, expected $commit" >&2
    exit 1
  fi
done

# Multi-UE GNU Radio flowgraph from the srsRAN docs (reference only; we run
# broker/zmq_broker.py, a headless equivalent of it).
DOCS="$UP/srsran_docs_multi_ue"
mkdir -p "$DOCS"
BASE="https://docs.srsran.com/projects/project/en/latest/_downloads"
fetch() { [ -f "$DOCS/$2" ] || curl -sSfL -o "$DOCS/$2" "$BASE/$1/$2"; }
fetch 0e089ea8fa3a22bf1eec673ab3dffd94 multi_ue_scenario.grc
fetch 4d9871497ca8f77f9be77893017336ff ue1_zmq.conf
fetch fb4d5b8873c7c26359114cf532945cf2 ue2_zmq.conf
fetch 6e3286da23d0455de1448774d06e96fa gnb_zmq.yaml
fetch 5d59e27a3d39c6f9b72df6ca2b01d0e2 subscriber_db.csv

echo "upstream ready in $UP"
