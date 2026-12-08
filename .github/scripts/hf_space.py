"""Resolve the Hugging Face Space that hosts the TactiX analysis server.

Prints `space=<owner/name>` and `url=<https://...hf.space>` lines for $GITHUB_OUTPUT.
Inputs (env): HF_TOKEN (secret), HF_SPACE (optional repo variable, "owner/name"),
TACTIX_SERVER_URL (optional repo variable that overrides the URL, e.g. a different host).
Prints nothing when no server is configured, so the site falls back to browser analysis.
"""
from __future__ import annotations

import json
import os
import re
import urllib.request

DEFAULT_NAME = "tactix-server"


def whoami(token: str) -> str | None:
    req = urllib.request.Request("https://huggingface.co/api/whoami-v2", headers={"Authorization": f"Bearer {token}"})
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            return json.load(r).get("name")
    except Exception as exc:  # noqa: BLE001
        print(f"::warning::Hugging Face token check failed: {exc}", flush=True)
        return None


def main() -> None:
    fixed = os.environ.get("TACTIX_SERVER_URL", "").strip().rstrip("/")
    token = os.environ.get("HF_TOKEN", "").strip()
    space = os.environ.get("HF_SPACE", "").strip()
    if not space and token:
        user = whoami(token)
        if user:
            space = f"{user}/{DEFAULT_NAME}"
    if space:
        print(f"space={space}")
    if fixed:
        print(f"url={fixed}")
    elif space:
        host = re.sub(r"[^a-z0-9-]", "-", space.replace("/", "-").lower())
        print(f"url=https://{host}.hf.space")


if __name__ == "__main__":
    main()
