#!/usr/bin/env bash
# Install KanjiLens for the current user on Linux / Steam Deck (Desktop Mode).
# No root needed and nothing touches SteamOS's read-only system partition:
# everything lives in ~/.local. Uses `uv` to fetch a private Python.
set -euo pipefail

REPO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
APP_DIR="${XDG_DATA_HOME:-$HOME/.local/share}/kanjilens-app"
BIN_DIR="$HOME/.local/bin"
DESKTOP_DIR="${XDG_DATA_HOME:-$HOME/.local/share}/applications"
PYTHON_VERSION="3.12"
WITH_TRANSLATION="${WITH_TRANSLATION:-1}"

mkdir -p "$APP_DIR" "$BIN_DIR" "$DESKTOP_DIR"

if ! command -v uv >/dev/null 2>&1 && [ ! -x "$HOME/.local/bin/uv" ]; then
  echo ">> Installing uv (Python package manager) into ~/.local/bin"
  curl -LsSf https://astral.sh/uv/install.sh | sh
fi
UV="$(command -v uv || echo "$HOME/.local/bin/uv")"

echo ">> Creating virtual environment in $APP_DIR/venv"
"$UV" venv --python "$PYTHON_VERSION" "$APP_DIR/venv"
PY="$APP_DIR/venv/bin/python"

echo ">> Installing CPU-only PyTorch (much smaller than the CUDA build)"
"$UV" pip install --python "$PY" torch --index-url https://download.pytorch.org/whl/cpu

EXTRAS="ocr"
[ "$WITH_TRANSLATION" = "1" ] && EXTRAS="ocr,translate"
echo ">> Installing KanjiLens [$EXTRAS]"
"$UV" pip install --python "$PY" "$REPO_DIR[$EXTRAS]"

ln -sf "$APP_DIR/venv/bin/kanjilens" "$BIN_DIR/kanjilens"

echo ">> Downloading dictionary + JLPT lists and building the database"
SETUP_ARGS=()
[ "$WITH_TRANSLATION" = "1" ] && SETUP_ARGS+=(--translation)
"$BIN_DIR/kanjilens" setup "${SETUP_ARGS[@]}"

echo ">> Pre-downloading the OCR model (~450 MB, one time)"
"$PY" -c "from kanjilens.ocr import OcrEngine; OcrEngine().warm_up()"

cp "$REPO_DIR/src/kanjilens/assets/kanjilens.png" "$APP_DIR/kanjilens.png"

cat > "$DESKTOP_DIR/kanjilens.desktop" <<EOF
[Desktop Entry]
Type=Application
Name=KanjiLens
Comment=Read Japanese in games: OCR, furigana, dictionary, JLPT
Exec=$BIN_DIR/kanjilens
Icon=$APP_DIR/kanjilens.png
Terminal=false
Categories=Education;Languages;
Keywords=japanese;ocr;furigana;dictionary;
Actions=capture;

[Desktop Action capture]
Name=Capture screen
Exec=$BIN_DIR/kanjilens capture
EOF

echo
echo "Done. Launch 'KanjiLens' from the app menu, or run: kanjilens"
echo "Steam Deck: in Steam (Desktop Mode) use 'Add a Non-Steam Game' and pick KanjiLens."
