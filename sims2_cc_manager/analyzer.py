"""Missing Mesh dependency heuristics and DBPF Resource Conflict analyzer for The Sims 2."""

from __future__ import annotations

import re
from collections import defaultdict
from pathlib import Path
from typing import Dict, List, Set

from .dbpf import HIGH_CONFLICT_TYPES, get_type_name
from .models import ConflictGroup, MeshWarning, PackageInfo, ResourceKey

_TOKEN_SPLIT_RE = re.compile(r"[^a-z0-9]+")

# Generic words that shouldn't count as a meaningful creator/item match
_GENERIC_TOKENS: Set[str] = {
    "mesh", "recolor", "recolour", "rec", "tex", "texture", "hair", "clothes",
    "dress", "top", "bottom", "outfit", "shoes", "acc", "accessory", "anime",
    "mmd", "sims2", "ts2", "s2", "package", "file", "new", "final", "fixed",
    "fix", "v1", "v2", "v3", "af", "am", "tf", "tm", "cf", "cm", "ef", "em",
    "yf", "ym", "cu", "pu", "tu", "au", "black", "white", "red", "blue", "pink",
    "blonde", "brown", "green", "purple", "grey", "gray", "dark", "light",
    "color", "colour", "set", "by", "for", "the", "and", "with", "no",
}

_RECOLOR_NAME_HINTS = ("recolor", "recolour", "_rec", "rec_", "swatch", "tex_", "_tex")
_CAS_CATEGORY_HINTS = {"Hair", "Clothes", "Accessories", "MMD", "Anime", "Recolor"}


def _meaningful_tokens(filename: str) -> Set[str]:
    stem = Path(filename).stem.lower()
    raw = _TOKEN_SPLIT_RE.split(stem)
    return {t for t in raw if len(t) >= 3 and t not in _GENERIC_TOKENS and not t.isdigit()}


def analyze_missing_meshes(packages: List[PackageInfo]) -> List[MeshWarning]:
    """Identify corrupt packages, wrong-game DBPF files, and CC suspected of missing a MESH.

    Combines real DBPF inspection (presence of GMDC/CRES/SHPE vs CAS/Recolor resources)
    with filename conventions (`MESH` / `M_` tags and matching creator/item tokens).
    """
    warnings: List[MeshWarning] = []

    # Build index of all known mesh packages (either DBPF has 3D mesh or filename has MESH/M_)
    mesh_packages: List[PackageInfo] = []
    mesh_token_index: Dict[str, List[PackageInfo]] = defaultdict(list)
    mesh_dirs: Set[Path] = set()

    for pkg in packages:
        if pkg.dbpf.is_valid_dbpf and not pkg.dbpf.is_wrong_game_version:
            if pkg.dbpf.has_mesh or pkg.filename_has_mesh_tag:
                mesh_packages.append(pkg)
                mesh_dirs.add(pkg.path.parent.resolve())
                for tok in _meaningful_tokens(pkg.name):
                    mesh_token_index[tok].append(pkg)

    for pkg in packages:
        dbpf = pkg.dbpf

        # 1. Corrupt / non-DBPF package
        if not dbpf.is_valid_dbpf:
            warnings.append(
                MeshWarning(
                    package=pkg,
                    severity="HIGH",
                    reason=dbpf.error or "Không đọc được cấu trúc DBPF",
                    suggestion="Kiểm tra lại file này (có thể bị hỏng hoặc là file nén bị đổi đuôi) và xóa/thay thế.",
                )
            )
            continue

        # 2. Wrong Sims version (Sims 3/4 DBPF v2.x inside Sims 2 Downloads)
        if dbpf.is_wrong_game_version:
            warnings.append(
                MeshWarning(
                    package=pkg,
                    severity="HIGH",
                    reason=dbpf.error or "Sai phiên bản DBPF (Sims 3/4)",
                    suggestion="Gỡ file này khỏi thư mục Downloads của The Sims 2 để tránh crash game.",
                )
            )
            continue

        # 3. Skip packages that ALREADY contain a 3D mesh or are pure gameplay mods
        if dbpf.has_mesh:
            continue
        if dbpf.has_mod_code and not dbpf.has_cas:
            continue

        # 4. Evaluate packages that contain CAS/Recolor data (or have recolor/CAS filename) without a 3D mesh
        lower_name = pkg.name.lower()
        looks_like_recolor_name = any(h in lower_name for h in _RECOLOR_NAME_HINTS)
        looks_like_cas_or_recolor = dbpf.has_cas or dbpf.has_recolor or looks_like_recolor_name

        if not looks_like_cas_or_recolor:
            continue

        # Check if a matching mesh exists in the library
        tokens = _meaningful_tokens(pkg.name)
        matched_meshes: Set[Path] = set()
        for tok in tokens:
            for m_pkg in mesh_token_index.get(tok, ()):
                if m_pkg.path != pkg.path:
                    matched_meshes.add(m_pkg.path)

        # Also check if the same non-root subfolder contains a MESH file
        same_folder_has_mesh = (
            pkg.path.parent.resolve() in mesh_dirs and len(pkg.relative_path.replace("\\", "/").split("/")) > 1
        )

        if matched_meshes:
            # Matching mesh found -> no warning needed
            continue

        if pkg.filename_has_mesh_tag and not dbpf.has_mesh:
            warnings.append(
                MeshWarning(
                    package=pkg,
                    severity="HIGH",
                    reason="Tên file có chữ MESH/M_ nhưng bên trong DBPF không chứa dữ liệu 3D (GMDC/CRES/SHPE)",
                    suggestion="Kiểm tra lại bản tải gốc — có thể người tạo đặt nhầm tên hoặc file chỉ là recolor.",
                )
            )
            continue

        if dbpf.has_cas and not same_folder_has_mesh:
            warnings.append(
                MeshWarning(
                    package=pkg,
                    severity="HIGH",
                    reason="File CAS (tóc/quần áo/phụ kiện) không chứa 3D Mesh (GMDC) và không tìm thấy file MESH / M_ tương ứng",
                    suggestion="Tìm và tải thêm file MESH đi kèm (nếu thiếu mesh, vào game sẽ bị tàng hình hoặc nhấp nháy xanh dương).",
                )
            )
        elif (dbpf.has_recolor or looks_like_recolor_name) and not same_folder_has_mesh:
            # Note: Makeup/Eyes/Skin recolors often use Maxis base meshes, so downgrade to MEDIUM
            if pkg.detected_category == "Makeup_Genetics":
                continue
            warnings.append(
                MeshWarning(
                    package=pkg,
                    severity="MEDIUM",
                    reason="File Recolor/Texture không có 3D Mesh bên trong và chưa thấy file MESH / M_ khớp tên",
                    suggestion="Nếu không phải recolor đồ gốc Maxis, hãy kiểm tra xem đã tải file MESH chưa.",
                )
            )

    severity_rank = {"HIGH": 0, "MEDIUM": 1, "INFO": 2}
    warnings.sort(key=lambda w: (severity_rank.get(w.severity, 9), w.package.relative_path.lower()))
    return warnings


def analyze_conflicts(packages: List[PackageInfo], max_conflicts: int = 400) -> List[ConflictGroup]:
    """Detect distinct .package files that override the exact same DBPF resource key (TGI)."""
    key_map: Dict[ResourceKey, List[PackageInfo]] = defaultdict(list)

    for pkg in packages:
        if not pkg.dbpf.is_valid_dbpf or pkg.dbpf.is_wrong_game_version:
            continue
        seen_in_pkg: Set[ResourceKey] = set()
        for rkey in pkg.dbpf.conflict_keys:
            if rkey not in seen_in_pkg:
                seen_in_pkg.add(rkey)
                key_map[rkey].append(pkg)

    conflicts: List[ConflictGroup] = []
    for rkey, pkgs in key_map.items():
        if len(pkgs) < 2:
            continue
        # Ignore if every conflicting package is an exact SHA-256 duplicate (already reported as duplicate)
        # Files without a hash have a unique size, so they cannot be byte-identical.
        unique_contents = {p.sha256 or f"path:{p.path}" for p in pkgs}
        if len(unique_contents) <= 1:
            continue

        severity = "HIGH" if rkey.type_id in HIGH_CONFLICT_TYPES else "MEDIUM"
        conflicts.append(
            ConflictGroup(
                resource_key=rkey,
                type_name=get_type_name(rkey.type_id),
                severity=severity,
                packages=sorted(pkgs, key=lambda p: p.relative_path.lower()),
            )
        )

    severity_rank = {"HIGH": 0, "MEDIUM": 1}
    conflicts.sort(key=lambda c: (severity_rank.get(c.severity, 9), -len(c.packages), c.type_name))
    return conflicts[:max_conflicts]
