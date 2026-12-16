#!/usr/bin/env bash
# Installs YieldFlow for the current user on Zorin OS / Ubuntu.
# Free software only. Does not install or enable any paid service.
set -euo pipefail
REPO_DIR="$(cd "$(dirname "$0")/.." && pwd)"
VENV="$HOME/.local/share/yieldflow-venv"

python3 -m venv "$VENV"
"$VENV/bin/pip" install --upgrade pip >/dev/null
"$VENV/bin/pip" install "$REPO_DIR"
"$VENV/bin/yieldflow" init

mkdir -p "$HOME/.config/systemd/user"
cp "$REPO_DIR/deploy/systemd/yieldflow.service" "$REPO_DIR/deploy/systemd/yieldflow.timer" "$HOME/.config/systemd/user/"
systemctl --user daemon-reload
systemctl --user enable --now yieldflow.timer

mkdir -p "$HOME/.local/bin"
ln -sf "$VENV/bin/yieldflow" "$HOME/.local/bin/yieldflow"
echo
echo "Installed. Try:  yieldflow status"
echo "Briefs go in:    \$HOME/yieldflow-data/briefs/"
