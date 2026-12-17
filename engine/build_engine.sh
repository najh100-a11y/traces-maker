#!/bin/zsh
# Bundle the Python engine into one folder program: build/dist/montage-engine/montage-engine
set -e
cd "$(dirname "$0")/.."
.venv/bin/python engine/build_engine.py
