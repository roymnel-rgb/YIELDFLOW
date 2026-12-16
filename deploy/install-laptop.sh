#!/usr/bin/env bash
# Installs YieldFlow for the current user on Zorin OS / Ubuntu.
# Free software only. Does not install or enable any paid service.
set -euo pipefail
REPO_DIR="$(cd "$(dirname "$0")/.." && pwd)"
VENV="$HOME/.local/share/yieldflow-venv"

if ! python3 -c "import venv, ensurepip" >/dev/null 2>&1; then
  echo "Python's venv module is missing. Install it with:"
  echo "  sudo apt install python3-venv python3-pip"
  echo "then run this script again."
  exit 1
fi
python3 -m venv "$VENV"
"$VENV/bin/pip" install --upgrade pip >/dev/null
"$VENV/bin/pip" install "$REPO_DIR"
"$VENV/bin/yieldflow" init

# Local AI model (free, runs on this laptop). About 4.7 GB, downloaded once.
MODEL="qwen2.5:7b-instruct"
if command -v ollama >/dev/null 2>&1; then
  if ! ollama list 2>/dev/null | grep -q "^$MODEL"; then
    echo "Downloading the local AI model ($MODEL)... this can take a while."
    ollama pull "$MODEL"
  fi
else
  echo "NOTE: Ollama is not installed. Install it from https://ollama.com/download/linux, then run: ollama pull $MODEL"
fi

mkdir -p "$HOME/.config/systemd/user"
cp "$REPO_DIR/deploy/systemd/yieldflow.service" "$REPO_DIR/deploy/systemd/yieldflow.timer" "$HOME/.config/systemd/user/"
systemctl --user daemon-reload
systemctl --user enable --now yieldflow.timer

mkdir -p "$HOME/.local/bin"
ln -sf "$VENV/bin/yieldflow" "$HOME/.local/bin/yieldflow"
echo
echo "Installed. Try:  yieldflow status"
echo "YieldFlow will now research, create and price products by itself. Check progress with: yieldflow status"
