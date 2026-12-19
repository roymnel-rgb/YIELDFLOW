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

# Payhip upload helper (free, Apache 2.0): a browser YieldFlow can fill in
# Payhip's product form with. About 150 MB, downloaded once. Optional: if this
# fails, the manual Payhip steps still work.
if "$VENV/bin/pip" install "$REPO_DIR[payhip]" >/dev/null && "$VENV/bin/python" -m playwright install chromium; then
  echo "Payhip upload helper ready (first time: yieldflow payhip signin)."
else
  echo "NOTE: the Payhip upload helper could not be installed; the manual Payhip steps still work."
fi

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
# Lets approved Payhip uploads open YieldFlow's browser window from the timer.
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
Comment=Run YieldFlow: start or stop it, approve products, publish, set prices, see sales and problems
Exec=$VENV/bin/yieldflow center
Icon=preferences-system
Terminal=false
Categories=Office;
StartupNotify=true
DESKTOP
update-desktop-database "$HOME/.local/share/applications" 2>/dev/null || true
echo
echo "Installed. Try:  yieldflow status"
echo "YieldFlow will now research, create and price products by itself. Check progress with: yieldflow status"
echo "Controls: yieldflow start | pause | resume | stop.  Dashboard: yieldflow ops --open"
echo "Run the business without the terminal: open 'YieldFlow Control Center' from the app menu (or type: yieldflow center)"
echo "Watch it work live: open 'YieldFlow Monitor' from the app menu, or type: yieldflow monitor"
echo "Nothing is published until you approve it: yieldflow listings, then yieldflow approve <product>"
