#!/bin/bash
set -eo pipefail
cd "$(dirname "$0")"
ff=$(../.venv/bin/python -c 'import imageio_ffmpeg as f;print(f.get_ffmpeg_exe())')
swiftc -parse-as-library export_review.swift -o data/review/export
data/review/export | "$ff" -v error -y -framerate 24 -f image2pipe -i - -i data/review/calls.m4a -map 0:v -map 1:a -vf 'scale=1080:1080:flags=lanczos,format=yuv420p' -c:v libx264 -preset fast -crf 17 -c:a copy -movflags +faststart -shortest data/review/checked.mp4
