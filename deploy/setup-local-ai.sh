#!/usr/bin/env bash
# One-time local AI setup for YieldFlow on Zorin OS / Ubuntu or Fedora. Run it with:
#
#   sudo ./deploy/setup-local-ai.sh            # recommended
#   sudo ./deploy/setup-local-ai.sh --skip-nvidia   # leave graphics drivers alone
#
# What it does (all free software, nothing paid, no trials):
#   1. Backs up the current Ollama configuration to /var/backups/yieldflow-ollama-<time>/.
#   2. Stops the extra "snap" copy of Ollama from starting (it is NOT removed and
#      its downloaded models are NOT deleted). Two copies fighting over the same
#      port made the official service crash-loop thousands of times.
#   3. Installs/updates Ollama with the official installer from ollama.com.
#   4. Copies every model from the snap copy into the official one (models
#      already there are kept; nothing is deleted).
#   5. Sets Ollama to: listen on this laptop only (127.0.0.1), refuse Ollama's
#      cloud models, keep one model in memory, and use memory-saving settings.
#   6. Starts Ollama at every boot (systemd) and checks that it answers.
#   7. Unless --skip-nvidia: installs the NVIDIA driver so Ollama can use the
#      GeForce card. Needs one restart afterwards.
#      - Zorin/Ubuntu: the driver Ubuntu recommends (as Zorin's "Additional
#        Drivers" app offers).
#      - Fedora: RPM Fusion's akmod-nvidia + CUDA support (free repositories
#        from rpmfusion.org), installed BEFORE Ollama so Ollama's own installer
#        finds a working driver and adds nothing of its own. With Secure Boot
#        on, the driver is only installed once its signing key is enrolled
#        (the script prints the steps).
#
# Safe to run more than once.
set -euo pipefail

SKIP_NVIDIA=0
for arg in "$@"; do
  case "$arg" in
    --skip-nvidia) SKIP_NVIDIA=1 ;;
    -h|--help) sed -n 2,25p "$0"; exit 0 ;;
    *) echo "Unknown option: $arg"; exit 2 ;;
  esac
done

if [ "$(id -u)" -ne 0 ]; then
  echo "Please run with sudo:  sudo $0 $*"
  exit 1
fi

say() { printf '\n\033[1;34m==> %s\033[0m\n' "$*"; }

# Which family of Linux this is: "debian" (Zorin, Ubuntu) or "fedora".
. /etc/os-release
case " ${ID:-} ${ID_LIKE:-} " in
  *" fedora "*|*" rhel "*) FAMILY=fedora ;;
  *" debian "*|*" ubuntu "*) FAMILY=debian ;;
  *) echo "This script supports Zorin OS / Ubuntu and Fedora (found: ${PRETTY_NAME:-unknown})."; exit 1 ;;
esac
say "Detected ${PRETTY_NAME:-$ID} (${FAMILY} family)"
if [ "$FAMILY" = fedora ]; then
  # Tools this script and Ollama's installer use (usually already present).
  dnf install -y curl zstd pciutils iproute >/dev/null
fi

NEED_REBOOT=0
HAS_NVIDIA=0
if command -v lspci >/dev/null && lspci | grep -qi 'nvidia'; then HAS_NVIDIA=1; fi

fedora_nvidia() {
  if command -v nvidia-smi >/dev/null && nvidia-smi >/dev/null 2>&1; then
    say "NVIDIA driver already working:"
    nvidia-smi --query-gpu=name,driver_version,memory.total --format=csv,noheader
    return
  fi
  local ver; ver="$(rpm -E %fedora)"
  if ! rpm -q rpmfusion-free-release rpmfusion-nonfree-release >/dev/null 2>&1; then
    say "Enabling the RPM Fusion repositories (free software repositories, no account or payment)"
    dnf install -y \
      "https://mirrors.rpmfusion.org/free/fedora/rpmfusion-free-release-${ver}.noarch.rpm" \
      "https://mirrors.rpmfusion.org/nonfree/fedora/rpmfusion-nonfree-release-${ver}.noarch.rpm"
  fi
  if command -v mokutil >/dev/null && mokutil --sb-state 2>/dev/null | grep -qi 'enabled'; then
    dnf install -y kmodtool akmods mokutil openssl >/dev/null
    [ -f /etc/pki/akmods/certs/public_key.der ] || kmodgenca -a
    if ! mokutil --test-key /etc/pki/akmods/certs/public_key.der 2>&1 | grep -qi 'already enrolled'; then
      echo
      echo "Secure Boot is on, so the NVIDIA driver must be signed with a key your laptop trusts."
      echo "Not installing the driver yet. To finish, run:"
      echo "  sudo mokutil --import /etc/pki/akmods/certs/public_key.der"
      echo "choose a one-time password, restart, pick 'Enroll MOK' on the blue screen, type that"
      echo "password, then run this script again. (Or use --skip-nvidia: YieldFlow works without the GPU.)"
      return
    fi
  fi
  say "Installing the NVIDIA driver from RPM Fusion (akmod-nvidia + CUDA support)"
  dnf install -y akmod-nvidia xorg-x11-drv-nvidia-cuda
  say "Building the driver for this kernel (can take several minutes; please wait)"
  akmods --force --kernels "$(uname -r)" || true
  if modinfo -k "$(uname -r)" -F version nvidia >/dev/null 2>&1; then
    echo "Driver built: $(modinfo -k "$(uname -r)" -F version nvidia)"
    NEED_REBOOT=1
  else
    echo "WARNING: the NVIDIA driver didn't finish building. Wait 5 minutes, then run this script again."
  fi
}

if [ "$FAMILY" = fedora ] && [ "$SKIP_NVIDIA" -eq 0 ] && [ "$HAS_NVIDIA" -eq 1 ]; then
  fedora_nvidia
elif [ "$FAMILY" = fedora ] && [ "$HAS_NVIDIA" -eq 1 ] && ! command -v nvidia-smi >/dev/null; then
  echo "Note: with no NVIDIA driver installed, Ollama's own installer may add NVIDIA's CUDA driver"
  echo "repository. To avoid that, run this script without --skip-nvidia."
fi
STAMP="$(date +%Y%m%d-%H%M%S)"
BACKUP="/var/backups/yieldflow-ollama-$STAMP"
SNAP_MODELS="/var/snap/ollama/common/models"
OFFICIAL_MODELS="/usr/share/ollama/.ollama/models"
DROPIN_DIR="/etc/systemd/system/ollama.service.d"

say "Backing up current Ollama settings to $BACKUP"
mkdir -p "$BACKUP"
cp -a /etc/systemd/system/ollama.service "$BACKUP/" 2>/dev/null || true
cp -a "$DROPIN_DIR" "$BACKUP/" 2>/dev/null || true
command -v ollama >/dev/null && ollama --version > "$BACKUP/version.txt" 2>&1 || true
ls -R "$SNAP_MODELS/manifests" > "$BACKUP/snap-models.txt" 2>/dev/null || true
ls -R "$OFFICIAL_MODELS/manifests" > "$BACKUP/official-models.txt" 2>/dev/null || true

if command -v snap >/dev/null && snap list ollama >/dev/null 2>&1; then
  say "Stopping the snap copy of Ollama (kept installed, models kept)"
  snap stop --disable ollama || true
fi
systemctl stop ollama 2>/dev/null || true

say "Installing/updating Ollama with the official installer (ollama.com/install.sh)"
TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT
curl -fsSL https://ollama.com/install.sh -o "$TMP/install.sh"
sh "$TMP/install.sh"

if [ -d "$SNAP_MODELS/manifests" ]; then
  say "Copying models from the snap copy (existing models are never overwritten)"
  mkdir -p "$OFFICIAL_MODELS"
  cp -a --update=none "$SNAP_MODELS/." "$OFFICIAL_MODELS/" 2>/dev/null \
    || cp -an "$SNAP_MODELS/." "$OFFICIAL_MODELS/"
  chown -R ollama:ollama /usr/share/ollama/.ollama
fi

say "Configuring Ollama: local only, no cloud models, memory-saving settings"
mkdir -p "$DROPIN_DIR"
cat > "$DROPIN_DIR/override.conf" <<'EOF'
# Written by YieldFlow deploy/setup-local-ai.sh. Previous version is in /var/backups/yieldflow-ollama-*/
[Service]
# Only programs on this laptop can reach Ollama (not the local network).
Environment="OLLAMA_HOST=127.0.0.1:11434"
# Never use Ollama's hosted cloud models: YieldFlow is local-only and free.
Environment="OLLAMA_NO_CLOUD=1"
# One model, one request at a time: fits 16 GB RAM alongside the desktop.
Environment="OLLAMA_MAX_LOADED_MODELS=1"
Environment="OLLAMA_NUM_PARALLEL=1"
# Keep the model loaded 10 minutes after use, then free the memory.
Environment="OLLAMA_KEEP_ALIVE=10m"
# Smaller memory use for the conversation context.
Environment="OLLAMA_FLASH_ATTENTION=1"
Environment="OLLAMA_KV_CACHE_TYPE=q8_0"
Environment="OLLAMA_CONTEXT_LENGTH=8192"
EOF

systemctl daemon-reload
systemctl enable ollama
systemctl restart ollama

say "Checking that Ollama answers"
for i in $(seq 1 30); do
  if curl -fsS http://127.0.0.1:11434/api/version >/dev/null 2>&1; then break; fi
  sleep 2
done
curl -fsS http://127.0.0.1:11434/api/version && echo
if ss -ltn | grep -q '0.0.0.0:11434\|\*:11434\|\[::\]:11434'; then
  echo "WARNING: Ollama is listening beyond this laptop. Check $DROPIN_DIR."
else
  echo "Ollama listens on 127.0.0.1 only. Good."
fi
ollama list || true
echo "Boot start: $(systemctl is-enabled ollama)"

if [ "$FAMILY" = debian ] && [ "$SKIP_NVIDIA" -eq 0 ] && [ "$HAS_NVIDIA" -eq 1 ]; then
  if command -v nvidia-smi >/dev/null && nvidia-smi >/dev/null 2>&1; then
    say "NVIDIA driver already working:"
    nvidia-smi --query-gpu=name,driver_version,memory.total --format=csv,noheader
  elif command -v ubuntu-drivers >/dev/null; then
    say "Installing the NVIDIA driver Ubuntu recommends for this GPU"
    apt-get update
    ubuntu-drivers install
    NEED_REBOOT=1
  else
    echo "ubuntu-drivers not found; skipping the NVIDIA driver. Use Zorin's 'Additional Drivers' app instead."
  fi
fi

say "Done"
echo "Backup of the old settings: $BACKUP"
if command -v snap >/dev/null && snap list ollama >/dev/null 2>&1; then
  echo "The snap copy of Ollama is stopped but still installed. When you're happy, you can remove it with:"
  echo "  sudo snap remove ollama"
fi
if [ "$NEED_REBOOT" -eq 1 ]; then
  echo
  echo "Please RESTART the laptop to switch on the NVIDIA driver. After the restart, run:"
  echo "  yieldflow llm-check"
fi
