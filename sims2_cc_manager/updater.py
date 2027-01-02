"""Check GitHub Releases for newer Sims2CCManager.exe versions (stdlib only)."""

from __future__ import annotations

import json
import re
import urllib.error
import urllib.request
from dataclasses import dataclass
from typing import Optional, Tuple


@dataclass(frozen=True)
class ReleaseCheckResult:
    current_version: str
    latest_version: str
    has_update: bool
    release_url: str
    exe_download_url: Optional[str] = None
    release_name: str = ""


def parse_version(tag: str) -> Tuple[int, ...]:
    """Parse a semantic tag like 'v1.2.3' into an integer tuple (1, 2, 3)."""
    cleaned = tag.strip().lstrip("vV")
    nums = [int(p) for p in re.findall(r"\d+", cleaned)]
    return tuple(nums) if nums else (0,)


def check_github_release(
    repo: str,
    current_version: str,
    timeout: float = 8.0,
) -> ReleaseCheckResult:
    """Query GitHub's latest release API for the repository.

    Raises RuntimeError with a human-readable Vietnamese message on failure.
    """
    api_url = f"https://api.github.com/repos/{repo}/releases/latest"
    req = urllib.request.Request(
        api_url,
        headers={
            "Accept": "application/vnd.github+json",
            "User-Agent": f"Sims2CCManager/{current_version}",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            data = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        if exc.code == 404:
            raise RuntimeError("Chưa có bản phát hành (Release) nào trên GitHub.") from exc
        raise RuntimeError(f"GitHub trả về lỗi HTTP {exc.code}: {exc.reason}") from exc
    except urllib.error.URLError as exc:
        raise RuntimeError(f"Không kết nối được GitHub: {exc.reason}") from exc
    except (OSError, ValueError) as exc:
        raise RuntimeError(f"Lỗi đọc dữ liệu từ GitHub: {exc}") from exc

    tag = str(data.get("tag_name") or "").strip()
    if not tag:
        raise RuntimeError("Phản hồi GitHub Release không có tag_name.")

    latest = tag.lstrip("vV")
    release_url = str(data.get("html_url") or f"https://github.com/{repo}/releases")
    exe_url: Optional[str] = None
    for asset in data.get("assets") or []:
        name = str(asset.get("name") or "")
        if name.lower().endswith(".exe"):
            exe_url = str(asset.get("browser_download_url") or "") or None
            break

    has_update = parse_version(latest) > parse_version(current_version)
    return ReleaseCheckResult(
        current_version=current_version,
        latest_version=latest,
        has_update=has_update,
        release_url=release_url,
        exe_download_url=exe_url,
        release_name=str(data.get("name") or tag),
    )
