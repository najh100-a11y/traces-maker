#!/bin/zsh
# Make the 31-second test video from the test material.
#   ./engine/run_test.sh [photo_folder] [song.mp3]
# Output: output/test_30s.mp4
set -e
cd "$(dirname "$0")/.."
PHOTOS="${1:-testdata/photos}"
SONG="${2:-testdata/song/song.mp3}"
PY=.venv/bin/python
mkdir -p work output
$PY engine/prepare_media.py "$PHOTOS" work
$PY engine/analyze_song.py "$SONG" work/song.json 2>/dev/null
$PY engine/auto_plan.py work work/plan_test_auto.json \
    --logo testdata/logo/logo_01.png --font testdata/font/BMHANNAPro.ttf --from-beat 40 --to-beat 96
$PY engine/montage.py work/plan_test_auto.json output/test_30s.mp4
echo "Done: output/test_30s.mp4"
