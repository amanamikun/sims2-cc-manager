"""Check GitHub Releases for newer Sims2CCManager.exe versions (stdlib only, no API rate limit)."""

from __future__ import annotations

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
    """Resolve https://github.com/{repo}/releases/latest redirect to get the latest tag.

    Avoids api.github.com's 60 req/hr unauthenticated rate limit.
    Raises RuntimeError with a human-readable Vietnamese message on failure.
    """
    latest_url = f"https://github.com/{repo}/releases/latest"
    req = urllib.request.Request(
        latest_url,
        method="HEAD",
        headers={"User-Agent": f"Sims2CCManager/{current_version}"},
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            final_url = resp.geturl()
    except urllib.error.HTTPError as exc:
        if exc.code == 404:
            raise RuntimeError("Chưa có bản phát hành (Release) nào trên GitHub.") from exc
        raise RuntimeError(f"GitHub trả về lỗi HTTP {exc.code}: {exc.reason}") from exc
    except urllib.error.URLError as exc:
        raise RuntimeError(f"Không kết nối được GitHub: {exc.reason}") from exc
    except OSError as exc:
        raise RuntimeError(f"Lỗi kết nối GitHub: {exc}") from exc

    marker = "/releases/tag/"
    if marker not in final_url:
        raise RuntimeError("Chưa có bản phát hành (Release) nào trên GitHub.")

    tag = final_url.split(marker, 1)[1].split("?", 1)[0].strip("/")
    if not tag:
        raise RuntimeError("Không xác định được phiên bản từ trang GitHub Release.")

    latest = tag.lstrip("vV")
    exe_url = f"https://github.com/{repo}/releases/download/{tag}/Sims2CCManager.exe"
    has_update = parse_version(latest) > parse_version(current_version)
    return ReleaseCheckResult(
        current_version=current_version,
        latest_version=latest,
        has_update=has_update,
        release_url=final_url,
        exe_download_url=exe_url,
        release_name=tag,
    )
