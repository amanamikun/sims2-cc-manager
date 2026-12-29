"""Core scanner for Sims 2 Downloads directory.

Built for large libraries (20GB+ / tens of thousands of files):
- DBPF parsing only reads the 96-byte header + index table, never the payloads.
- SHA-256 is only computed for files that share their exact byte size with
  another file; a file with a unique size cannot be a byte-identical duplicate.
- Same-size files are first compared by a hash of their first 64KB; the full
  SHA-256 is only computed when that partial hash also collides.
- Hashes are cached by (path, size, mtime) so re-scans skip unchanged files.
- File reads run on a thread pool, and the scan can be cancelled.
"""

from __future__ import annotations

import difflib
import hashlib
import os
import re
import threading
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime
from pathlib import Path
from typing import Callable, Dict, List, Optional, Set, Tuple

from .analyzer import analyze_conflicts, analyze_missing_meshes
from .dbpf import parse_dbpf
from .hashcache import HashCache, default_cache_path
from .models import (
    ArchiveItem,
    DBPFInfo,
    DuplicateGroup,
    PackageInfo,
    ScanResult,
    SimilarNamePair,
)
from .organizer import (
    DEFAULT_CATEGORY_RULES,
    clean_filename,
    detect_category,
    has_mesh_keyword,
)

ARCHIVE_EXTENSIONS = {".zip", ".rar", ".7z"}
IGNORED_DIRS = {"_quarantine", "_extracted_archives_backup", ".git", "__pycache__"}
PARTIAL_HASH_BYTES = 65536
READ_CHUNK = 1024 * 1024
DEFAULT_WORKERS = 4

ProgressCallback = Optional[Callable[[int, int, str], None]]

_VERSION_NOISE_RE = re.compile(
    r"(?i)(?:\b(?:v\d+(?:\.\d+)?|copy|fixed|fix|final|edit|new|old|update|updated|recolor|rec)\b|\(\d+\))"
)
_NON_ALNUM_RE = re.compile(r"[^a-z0-9]+")


class ScanCancelled(Exception):
    """Raised when the user cancels a running scan."""


def compute_sha256(file_path: Path) -> str:
    """Compute the full SHA-256 hex digest using buffered streaming."""
    h = hashlib.sha256()
    with file_path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(READ_CHUNK), b""):
            h.update(chunk)
    return h.hexdigest()


def compute_partial_sha256(file_path: Path) -> str:
    """SHA-256 of the first 64KB only (cheap pre-filter for same-size files)."""
    with file_path.open("rb") as fh:
        return hashlib.sha256(fh.read(PARTIAL_HASH_BYTES)).hexdigest()


def normalize_for_similarity(filename: str) -> str:
    """Normalize a filename stem for fuzzy similarity comparison."""
    stem = Path(filename).stem.lower()
    stem = _VERSION_NOISE_RE.sub(" ", stem)
    stem = _NON_ALNUM_RE.sub(" ", stem).strip()
    return re.sub(r"\s+", " ", stem)


def find_exact_duplicates(packages: List[PackageInfo]) -> List[DuplicateGroup]:
    """Group .package files that share the exact same SHA-256 digest."""
    by_hash: Dict[str, List[PackageInfo]] = defaultdict(list)
    for pkg in packages:
        if pkg.sha256:
            by_hash[pkg.sha256].append(pkg)

    groups: List[DuplicateGroup] = []
    for digest, items in by_hash.items():
        if len(items) > 1:
            items_sorted = sorted(items, key=lambda p: (len(p.relative_path), p.relative_path.lower()))
            groups.append(
                DuplicateGroup(
                    sha256=digest,
                    size_bytes=items_sorted[0].size_bytes,
                    files=items_sorted,
                )
            )
    groups.sort(key=lambda g: g.wasted_bytes, reverse=True)
    return groups


def find_similar_filenames(
    packages: List[PackageInfo],
    threshold: float = 0.84,
    max_pairs: int = 500,
) -> List[SimilarNamePair]:
    """Detect distinct non-identical files whose names are very similar.

    Uses token bucketing + SequenceMatcher so it scales to thousands of files.
    """
    normalized: List[Tuple[PackageInfo, str, Set[str]]] = []
    token_buckets: Dict[str, List[int]] = defaultdict(list)

    for idx, pkg in enumerate(packages):
        norm = normalize_for_similarity(pkg.name)
        tokens = {t for t in norm.split() if len(t) >= 3}
        normalized.append((pkg, norm, tokens))
        if tokens:
            for tok in tokens:
                token_buckets[tok].append(idx)
        elif norm:
            token_buckets[norm[:4]].append(idx)

    candidate_pairs: Set[Tuple[int, int]] = set()
    for indices in token_buckets.values():
        # Skip overly generic buckets (e.g. "mesh" or "hair" matching 500 files)
        if len(indices) > 120:
            continue
        for i_pos in range(len(indices)):
            i = indices[i_pos]
            for j_pos in range(i_pos + 1, len(indices)):
                j = indices[j_pos]
                candidate_pairs.add((i, j) if i < j else (j, i))

    results: List[SimilarNamePair] = []
    for i, j in candidate_pairs:
        pkg_a, norm_a, tok_a = normalized[i]
        pkg_b, norm_b, tok_b = normalized[j]

        if pkg_a.sha256 and pkg_a.sha256 == pkg_b.sha256:
            continue
        if not norm_a or not norm_b:
            continue
        # Mesh + recolor companion pairs are expected, not accidental duplicates
        if pkg_a.filename_has_mesh_tag != pkg_b.filename_has_mesh_tag:
            continue

        if norm_a == norm_b:
            ratio = 0.99
            reason = "Tên gốc sau chuẩn hóa giống hệt nhau (khác phiên bản/ký tự)"
        else:
            matcher = difflib.SequenceMatcher(None, norm_a, norm_b)
            if matcher.real_quick_ratio() < threshold or matcher.quick_ratio() < threshold:
                continue
            ratio = matcher.ratio()
            if ratio < threshold:
                continue
            shared = sorted(tok_a & tok_b)
            reason = f"Tên gần giống ({int(ratio * 100)}%)"
            if shared:
                reason += f" — chung từ khóa: {', '.join(shared[:4])}"

        results.append(SimilarNamePair(file_a=pkg_a, file_b=pkg_b, similarity=ratio, reason=reason))

    results.sort(key=lambda p: p.similarity, reverse=True)
    return results[:max_pairs]


def _check_cancel(cancel_event: Optional[threading.Event]) -> None:
    if cancel_event is not None and cancel_event.is_set():
        raise ScanCancelled()


def scan_downloads(
    root_dir: Path,
    category_rules: Optional[Dict[str, List[str]]] = None,
    progress_cb: ProgressCallback = None,
    similarity_threshold: float = 0.84,
    cancel_event: Optional[threading.Event] = None,
    cache_path: Optional[Path] = None,
    use_cache: bool = True,
    workers: int = DEFAULT_WORKERS,
) -> ScanResult:
    """Scan a Sims 2 Downloads directory completely and run all analyses."""
    root = Path(root_dir).resolve()
    rules = category_rules if category_rules is not None else DEFAULT_CATEGORY_RULES
    cache = HashCache((cache_path or default_cache_path()) if use_cache else None)
    workers = max(1, workers)

    def report(curr: int, total: int, msg: str) -> None:
        if progress_cb:
            progress_cb(curr, total, msg)

    # ---- Phase 1: list files (stat comes free from os.scandir on Windows) ----
    report(0, 1, "Đang liệt kê file trong thư mục...")
    pkg_entries: List[Tuple[Path, int, int, float, float]] = []  # path, size, mtime_ns, mtime, ctime
    archives: List[ArchiveItem] = []
    other_count = 0

    stack = [root]
    while stack:
        _check_cancel(cancel_event)
        cur = stack.pop()
        try:
            with os.scandir(cur) as it:
                entries = list(it)
        except OSError:
            continue
        for entry in entries:
            try:
                if entry.is_dir(follow_symlinks=False):
                    if entry.name.lower() not in IGNORED_DIRS:
                        stack.append(Path(entry.path))
                    continue
                ext = os.path.splitext(entry.name)[1].lower()
                if ext == ".package":
                    st = entry.stat()
                    pkg_entries.append((Path(entry.path), st.st_size, st.st_mtime_ns, st.st_mtime, st.st_ctime))
                elif ext in ARCHIVE_EXTENSIONS:
                    st = entry.stat()
                    p = Path(entry.path)
                    archives.append(
                        ArchiveItem(
                            path=p,
                            relative_path=str(p.relative_to(root)),
                            name=entry.name,
                            extension=ext,
                            size_bytes=st.st_size,
                            modified_time=datetime.fromtimestamp(st.st_mtime),
                        )
                    )
                else:
                    other_count += 1
            except OSError:
                continue
        if len(pkg_entries) % 2000 == 0 and pkg_entries:
            report(0, 1, f"Đang liệt kê... đã thấy {len(pkg_entries)} file .package")

    n = len(pkg_entries)
    total_bytes = sum(e[1] for e in pkg_entries)

    # ---- Phase 2: parse DBPF header + index (small reads, parallel) ----
    dbpf_results: List[Optional[DBPFInfo]] = [None] * n
    with ThreadPoolExecutor(max_workers=workers) as pool:
        futures = {pool.submit(parse_dbpf, e[0]): i for i, e in enumerate(pkg_entries)}
        done = 0
        for fut in as_completed(futures):
            if cancel_event is not None and cancel_event.is_set():
                for f in futures:
                    f.cancel()
                raise ScanCancelled()
            dbpf_results[futures[fut]] = fut.result()
            done += 1
            if done % 50 == 0 or done == n:
                report(done, max(n, 1), f"Đọc cấu trúc DBPF ({done}/{n})")

    # ---- Phase 3: hash only files that could be duplicates ----
    sha_results: List[str] = [""] * n
    by_size: Dict[int, List[int]] = defaultdict(list)
    for i, (_p, size, _m, _mt, _ct) in enumerate(pkg_entries):
        if size > 0:
            by_size[size].append(i)
    size_candidates = [i for idxs in by_size.values() if len(idxs) > 1 for i in idxs]

    partial: Dict[int, str] = {}
    cached_full: Dict[int, str] = {}
    to_partial: List[int] = []
    for i in size_candidates:
        p, size, mtime_ns, _mt, _ct = pkg_entries[i]
        c_partial, c_full = cache.get(p, size, mtime_ns)
        if c_partial:
            partial[i] = c_partial
            if c_full:
                cached_full[i] = c_full
        else:
            to_partial.append(i)

    def _partial_job(i: int) -> Tuple[int, str]:
        try:
            return i, compute_partial_sha256(pkg_entries[i][0])
        except OSError:
            return i, ""

    with ThreadPoolExecutor(max_workers=workers) as pool:
        done = 0
        for fut in as_completed([pool.submit(_partial_job, i) for i in to_partial]):
            _check_cancel(cancel_event)
            i, digest = fut.result()
            if digest:
                partial[i] = digest
                p, size, mtime_ns, _mt, _ct = pkg_entries[i]
                full_if_small = digest if size <= PARTIAL_HASH_BYTES else ""
                cache.put(p, size, mtime_ns, digest, full_if_small)
                if full_if_small:
                    cached_full[i] = full_if_small
            done += 1
            if done % 100 == 0 or done == len(to_partial):
                report(done, max(len(to_partial), 1), f"So khớp nhanh file cùng kích thước ({done}/{len(to_partial)})")

    by_partial: Dict[Tuple[int, str], List[int]] = defaultdict(list)
    for i, digest in partial.items():
        by_partial[(pkg_entries[i][1], digest)].append(i)
    full_candidates = [i for idxs in by_partial.values() if len(idxs) > 1 for i in idxs]

    to_full = [i for i in full_candidates if i not in cached_full]
    for i in full_candidates:
        if i in cached_full:
            sha_results[i] = cached_full[i]

    full_bytes_total = sum(pkg_entries[i][1] for i in to_full)
    full_bytes_done = 0

    def _full_job(i: int) -> Tuple[int, str]:
        try:
            return i, compute_sha256(pkg_entries[i][0])
        except OSError:
            return i, ""

    with ThreadPoolExecutor(max_workers=workers) as pool:
        for fut in as_completed([pool.submit(_full_job, i) for i in to_full]):
            _check_cancel(cancel_event)
            i, digest = fut.result()
            p, size, mtime_ns, _mt, _ct = pkg_entries[i]
            full_bytes_done += size
            if digest:
                sha_results[i] = digest
                cache.put(p, size, mtime_ns, partial.get(i, ""), digest)
            pct_total = max(full_bytes_total, 1)
            report(
                full_bytes_done,
                pct_total,
                f"Tính SHA-256 file nghi trùng ({full_bytes_done / 1048576:.0f}/{full_bytes_total / 1048576:.0f} MB)",
            )

    try:
        cache.save()
    except OSError:
        # Cache is an optimisation only; the scan result is still complete.
        pass

    # ---- Phase 4: build package records ----
    packages: List[PackageInfo] = []
    for i, (fpath, size, _mtime_ns, mtime, ctime) in enumerate(pkg_entries):
        dbpf = dbpf_results[i] or DBPFInfo(error="Không đọc được file")
        clean_name = clean_filename(fpath.name)
        bad_name = clean_name != fpath.name
        packages.append(
            PackageInfo(
                path=fpath,
                relative_path=str(fpath.relative_to(root)),
                name=fpath.name,
                size_bytes=size,
                modified_time=datetime.fromtimestamp(mtime),
                created_time=datetime.fromtimestamp(ctime),
                sha256=sha_results[i],
                dbpf=dbpf,
                detected_category=detect_category(fpath.name, dbpf, rules),
                has_bad_filename=bad_name,
                suggested_clean_name=clean_name if bad_name else None,
                filename_has_mesh_tag=has_mesh_keyword(fpath.name),
            )
        )

    _check_cancel(cancel_event)
    report(1, 1, "Đang phân tích trùng lặp, thiếu Mesh và xung đột...")

    duplicates = find_exact_duplicates(packages)
    similar_pairs = find_similar_filenames(packages, threshold=similarity_threshold)
    mesh_warnings = analyze_missing_meshes(packages)
    conflicts = analyze_conflicts(packages)

    return ScanResult(
        root_dir=root,
        scanned_at=datetime.now(),
        packages=packages,
        archives=sorted(archives, key=lambda a: a.relative_path.lower()),
        duplicates=duplicates,
        similar_pairs=similar_pairs,
        mesh_warnings=mesh_warnings,
        conflicts=conflicts,
        other_files_count=other_count,
        hashed_bytes=full_bytes_total,
        total_bytes=total_bytes,
    )
