#!/usr/bin/env bash
# Download the public Kaggle datasets the notebook reads into data/ext/ (each into its own folder).
# The competition data (data/competition) must be downloaded from the competition page after accepting the rules.
set -euo pipefail
cd "$(dirname "$0")/.."
fetch() {  # fetch <owner/dataset> <folder>
  mkdir -p "data/ext/$2" && tmp="$(mktemp -d)"
  curl -sSL -o "$tmp/d.zip" "https://www.kaggle.com/api/v1/datasets/download/$1"
  unzip -q -o "$tmp/d.zip" -d "data/ext/$2" && rm -rf "$tmp"
}
fetch tonylica/quantum-ai-32-85306-task-generators tony
fetch asteriospanoras/qcc-circuit-atlas atlas
fetch syed3000/vqcc-own-circuit-portfolio syed
du -sh data/ext/*
