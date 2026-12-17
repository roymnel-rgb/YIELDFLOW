"""Minimal Bluesky client over the official AT Protocol HTTP API (free).

Checked 2026-12-17:
- Bluesky's bot guide (atproto.com/guides/bot-tutorial): bots that post on a
  regular interval "are welcome"; they should self-label as bots, use an app
  password, respect rate limits, and only interact with people who tagged
  them. YieldFlow only posts; it never likes, follows, replies or reposts.
- Community Guidelines (bsky.social/about/support/community-guidelines),
  3.1.4: commercial content must clearly identify its commercial nature. Every
  post says it is from the shop.

Authentication uses an *app password* the owner creates in Bluesky's settings,
never the account password.
"""
from __future__ import annotations

import json
import urllib.error
import urllib.request
from dataclasses import dataclass
from datetime import datetime, timezone

from .. import __version__


class BlueskyError(RuntimeError):
    pass


def grapheme_len(text: str) -> int:
    # Good enough for our ASCII-heavy posts; Bluesky's limit is 300 graphemes.
    return len(text)


@dataclass
class Bluesky:
    handle: str
    app_password: str
    service: str = "https://bsky.social"
    opener: object = None
    timeout: float = 30
    _session: dict | None = None

    def _xrpc(self, method: str, nsid: str, body=None, raw: bytes | None = None, content_type: str = "application/json", auth=True) -> dict:
        headers = {"User-Agent": f"YieldFlow/{__version__}", "Content-Type": content_type}
        if auth:
            headers["Authorization"] = f"Bearer {self.session()['accessJwt']}"
        data = raw if raw is not None else (json.dumps(body).encode() if body is not None else None)
        req = urllib.request.Request(f"{self.service}/xrpc/{nsid}", data=data, method=method, headers=headers)
        opener = self.opener or urllib.request.urlopen
        try:
            with opener(req, timeout=self.timeout) as r:
                payload = r.read()
                return json.loads(payload) if payload else {}
        except urllib.error.HTTPError as exc:
            raise BlueskyError(f"Bluesky {nsid}: HTTP {exc.code} {exc.read().decode(errors='replace')[:300]}") from exc
        except urllib.error.URLError as exc:
            raise BlueskyError(f"Bluesky unreachable: {exc.reason}") from exc

    def session(self) -> dict:
        if self._session is None:
            self._session = self._xrpc(
                "POST", "com.atproto.server.createSession", {"identifier": self.handle, "password": self.app_password}, auth=False
            )
        return self._session

    @property
    def did(self) -> str:
        return self.session()["did"]

    def ensure_bot_label(self) -> bool:
        """Self-label the profile as a bot (Bluesky's best practice). Returns True if changed."""
        try:
            rec = self._xrpc("GET", f"com.atproto.repo.getRecord?repo={self.did}&collection=app.bsky.actor.profile&rkey=self")
            value = rec.get("value", {})
        except BlueskyError:
            value = {}
        labels = value.get("labels", {}).get("values", [])
        if any(lbl.get("val") == "bot" for lbl in labels):
            return False
        value["$type"] = "app.bsky.actor.profile"
        value["labels"] = {"$type": "com.atproto.label.defs#selfLabels", "values": labels + [{"val": "bot"}]}
        self._xrpc("POST", "com.atproto.repo.putRecord", {"repo": self.did, "collection": "app.bsky.actor.profile", "rkey": "self", "record": value})
        return True

    def upload_image(self, data: bytes, mime: str = "image/png") -> dict:
        if len(data) > 1_000_000:
            raise BlueskyError("image over Bluesky's 1 MB limit")
        return self._xrpc("POST", "com.atproto.repo.uploadBlob", raw=data, content_type=mime)["blob"]

    def post_link(self, text: str, url: str, title: str, description: str, thumb: dict | None = None) -> str:
        if grapheme_len(text) > 300:
            raise BlueskyError("post longer than 300 characters")
        external = {"uri": url, "title": title[:300], "description": description[:1000]}
        if thumb:
            external["thumb"] = thumb
        record = {
            "$type": "app.bsky.feed.post",
            "text": text,
            "createdAt": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
            "langs": ["en"],
            "embed": {"$type": "app.bsky.embed.external", "external": external},
        }
        out = self._xrpc("POST", "com.atproto.repo.createRecord", {"repo": self.did, "collection": "app.bsky.feed.post", "record": record})
        return out["uri"]
