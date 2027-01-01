#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
blood check
blood lint
blood test
blood build -o video-diff
python3 -m unittest -v test_media test_sound
