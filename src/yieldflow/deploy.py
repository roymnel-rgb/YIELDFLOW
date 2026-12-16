"""Deploy the storefront to Cloudflare Pages (free plan).

Uses Cloudflare's official ``wrangler`` CLI. Credentials come from the local
``secrets.toml`` (never the repository). Deploys only when something changed,
to stay well inside the free plan's monthly build allowance.

Once ``yieldflow store setup`` has run, the deployment also carries the store
worker (PayPal checkout, downloads, ledger); see ``store_setup.py``.
"""
from __future__ import annotations

import hashlib
import os
import shutil
import subprocess
from pathlib import Path

from .config import Config


def site_hash(site_dir: Path) -> str:
    h = hashlib.sha256()
    for p in sorted(site_dir.rglob("*")):
        if p.is_file():
            h.update(str(p.relative_to(site_dir)).encode())
            h.update(p.read_bytes())
    return h.hexdigest()


def configured(cfg: Config) -> bool:
    cf = cfg.secrets.get("cloudflare", {})
    return bool(cfg.pages_project and cf.get("api_token") and cf.get("account_id"))


def deploy(cfg: Config, force: bool = False) -> str:
    if not configured(cfg):
        return "skipped: Cloudflare Pages not configured (see SETUP_CHECKLIST.md)"
    from . import store, store_setup

    marker = cfg.home / ".last-deployed-hash"
    current = site_hash(cfg.site_dir)
    state = store.load_state(cfg)
    if state.get("d1_id"):
        h = hashlib.sha256(current.encode())
        h.update(site_hash(store_setup.worker_dir()).encode())
        h.update(store_setup.wrangler_toml(cfg, state).encode())
        current = h.hexdigest()
        if not force and marker.exists() and marker.read_text().strip() == current:
            return "skipped: store unchanged"
        msg = store_setup.deploy(cfg)
        marker.write_text(current)
        return msg
    if not force and marker.exists() and marker.read_text().strip() == current:
        return "skipped: site unchanged"
    npx = shutil.which("npx")
    if not npx:
        return "skipped: Node.js/npx not installed"
    cf = cfg.secrets["cloudflare"]
    env = dict(os.environ, CLOUDFLARE_API_TOKEN=cf["api_token"], CLOUDFLARE_ACCOUNT_ID=cf["account_id"], WRANGLER_SEND_METRICS="false")
    result = subprocess.run(
        [npx, "--yes", "wrangler@4", "pages", "deploy", str(cfg.site_dir), "--project-name", cfg.pages_project, "--branch", "main"],
        env=env,
        capture_output=True,
        text=True,
        timeout=600,
    )
    if result.returncode != 0:
        raise RuntimeError(f"wrangler failed: {result.stderr[-1500:]}")
    marker.write_text(current)
    return f"deployed to https://{cfg.pages_project}.pages.dev"
