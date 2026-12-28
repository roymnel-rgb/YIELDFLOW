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

# Local AI model (free, runs on this laptop), as set in ~/yieldflow-data/config.toml.
MODEL="$("$VENV/bin/python" -c 'from yieldflow import config; print(config.load().llm_model)')"
if command -v ollama >/dev/null 2>&1 && curl -fsS -m 5 http://127.0.0.1:11434/api/version >/dev/null 2>&1; then
  if ! ollama list 2>/dev/null | grep -q "^$MODEL"; then
    echo "Downloading the local AI model ($MODEL)... this can take a while."
    ollama pull "$MODEL"
  fi
else
  echo "NOTE: Ollama is not installed or not running. Set it up with:"
  echo "  sudo $REPO_DIR/deploy/setup-local-ai.sh"
  echo "(YieldFlow downloads the model $MODEL by itself once Ollama runs.)"
fi

mkdir -p "$HOME/.config/systemd/user"
cp "$REPO_DIR/deploy/systemd/yieldflow.service" "$REPO_DIR/deploy/systemd/yieldflow.timer" "$HOME/.config/systemd/user/"
systemctl --user daemon-reload
# Lets a browser task open its window from the timer (none is switched on today, see docs/BROWSER_AUTOMATION.md).
systemctl --user import-environment DISPLAY WAYLAND_DISPLAY XAUTHORITY 2>/dev/null || true
systemctl --user enable --now yieldflow.timer

mkdir -p "$HOME/.local/bin"
ln -sf "$VENV/bin/yieldflow" "$HOME/.local/bin/yieldflow"

# App-menu entry for the live monitor (opens a read-only page on this laptop).
mkdir -p "$HOME/.local/share/applications"
cat > "$HOME/.local/share/applications/yieldflow-monitor.desktop" <<DESKTOP
[Desktop Entry]
Type=Application
Name=YieldFlow Monitor
Comment=Watch what YieldFlow is doing: progress, products, demand, uploads, sales
Exec=$VENV/bin/yieldflow monitor --web
Icon=utilities-system-monitor
Terminal=false
Categories=Office;Monitor;
DESKTOP
# App-menu entry for the Control Center (start/stop, approvals, publishing, prices, sales).
cat > "$HOME/.local/share/applications/yieldflow-control-center.desktop" <<DESKTOP
[Desktop Entry]
Type=Application
Name=YieldFlow Control Center
Comment=Run YieldFlow: approve products once for each marketplace, see where they are on sale, sales and problems
Exec=$VENV/bin/yieldflow center
Icon=preferences-system
Terminal=false
Categories=Office;
StartupNotify=true
DESKTOP
update-desktop-database "$HOME/.local/share/applications" 2>/dev/null || true
echo
echo "Installed. YieldFlow now researches, makes, checks and prices products by itself."
echo
echo "Open 'YieldFlow Control Center' from the app menu (or type: yieldflow center). There you:"
echo "  1. approve each product once and tick the marketplaces it may go to. Nothing is published before that;"
echo "  2. connect Gumroad (Marketplaces tab). It then fills itself;"
echo "  3. upload the books Amazon only takes from you, with a copy button for every field (about 10 minutes each)."
echo
echo "The free one-time sign-ups are in SETUP_CHECKLIST.md. Nothing here costs money."
echo "In the terminal: yieldflow status | listings | marketplaces | sales, and start | pause | resume | stop"
echo "Watch it work live: open 'YieldFlow Monitor' from the app menu, or type: yieldflow monitor"
