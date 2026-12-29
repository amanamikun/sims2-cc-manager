"""Persistent hash cache so re-scanning a 20GB+ library does not re-read unchanged files."""

from __future__ import annotations

import json
import os
import threading
from pathlib import Path
from typing import Dict, List, Optional, Tuple

CACHE_VERSION = 1


def default_cache_path() -> Path:
    base = os.environ.get("LOCALAPPDATA") or str(Path.home())
    return Path(base) / "Sims2CCManager" / "hash_cache.json"


class HashCache:
    """Maps absolute path -> (size, mtime_ns, partial_sha256, full_sha256).

    An entry is only reused when size and mtime_ns both match, so edited or
    replaced files are always re-hashed.
    """

    def __init__(self, path: Optional[Path]) -> None:
        self.path = path
        self._data: Dict[str, List] = {}
        self._lock = threading.Lock()
        self._dirty = False
        if path is not None and path.is_file():
            try:
                raw = json.loads(path.read_text(encoding="utf-8"))
                if raw.get("version") == CACHE_VERSION:
                    self._data = raw.get("entries", {})
            except (OSError, ValueError):
                # Corrupt cache: start empty; it is rebuilt on this scan.
                self._data = {}

    def get(self, file_path: Path, size: int, mtime_ns: int) -> Tuple[str, str]:
        with self._lock:
            entry = self._data.get(str(file_path))
        if entry and entry[0] == size and entry[1] == mtime_ns:
            return entry[2] or "", entry[3] or ""
        return "", ""

    def put(self, file_path: Path, size: int, mtime_ns: int, partial: str, full: str) -> None:
        with self._lock:
            self._data[str(file_path)] = [size, mtime_ns, partial, full]
            self._dirty = True

    def save(self) -> None:
        if self.path is None or not self._dirty:
            return
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        with self._lock:
            payload = {"version": CACHE_VERSION, "entries": self._data}
            tmp.write_text(json.dumps(payload, separators=(",", ":")), encoding="utf-8")
        os.replace(tmp, self.path)
        self._dirty = False
