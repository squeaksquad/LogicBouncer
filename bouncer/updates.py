"""Check GitHub Releases for a newer version of Logic Bouncer.

Uses the system curl rather than urllib: the frozen app's bundled Python has
no CA bundle, while /usr/bin/curl trusts the macOS keychain.
"""

import json
import re
import subprocess
from typing import Optional

from . import GITHUB_REPO, __version__


def _parse(version: str) -> tuple:
    return tuple(int(n) for n in re.findall(r"\d+", version)[:3])


def check_for_update(timeout: float = 5.0) -> Optional[tuple]:
    """Return (latest_version, release_url) if a newer release exists, else None.

    Never raises: any network or parse failure just means "no update".
    """
    url = f"https://api.github.com/repos/{GITHUB_REPO}/releases/latest"
    try:
        out = subprocess.run(
            ["/usr/bin/curl", "-fsSL", "--max-time", str(timeout),
             "-H", "Accept: application/vnd.github+json", url],
            capture_output=True, text=True, timeout=timeout + 2,
        )
        if out.returncode != 0:
            return None
        data = json.loads(out.stdout)
        tag = data.get("tag_name") or ""
        if data.get("draft") or data.get("prerelease") or not tag:
            return None
        if _parse(tag) > _parse(__version__):
            return tag.lstrip("v"), data.get("html_url") or \
                f"https://github.com/{GITHUB_REPO}/releases/latest"
    except Exception:
        pass
    return None
