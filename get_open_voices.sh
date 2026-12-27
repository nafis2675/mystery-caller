#!/bin/bash
# Adds free, open-licence voices (Kokoro, Apache 2.0), so call recordings can be published.
# Downloads about 355 MB from the kokoro-onnx project on GitHub, once.
set -e
cd "$(dirname "$0")"
[ -x .venv/bin/python ] || python3 -m venv .venv
.venv/bin/pip install --quiet openpyxl kokoro-onnx
mkdir -p open_voices
get() {
  if [ "$(shasum -a 256 "open_voices/$1" 2>/dev/null | cut -d' ' -f1)" != "$2" ]; then
    curl -L --fail --progress-bar -o "open_voices/$1" "https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.0/$1"
    [ "$(shasum -a 256 "open_voices/$1" | cut -d' ' -f1)" = "$2" ] || { rm -f "open_voices/$1"; echo "The download of $1 was damaged. Run this again."; exit 1; }
  fi
}
get kokoro-v1.0.onnx 7d5df8ecf7d4b1878015a32686053fd0eebe2bc377234608764cc0ef3636a6c5
get voices-v1.0.bin bca610b8308e8d99f32e6fe4197e7ec01679264efed0cac9140fe9c29f1fbf7d
echo "Done. Restart the console and choose 'Open voices' under Models and voices."
