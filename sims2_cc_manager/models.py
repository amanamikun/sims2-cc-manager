"""Data models for Sims 2 CC & Mod Library Manager."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Dict, List, Optional, Tuple


@dataclass(frozen=True, slots=True)
class ResourceKey:
    """Unique DBPF TGI resource identifier."""

    type_id: int
    group_id: int
    instance_id: int
    instance2: int = 0

    def short_str(self) -> str:
        if self.instance2:
            return (
                f"0x{self.type_id:08X}:0x{self.group_id:08X}:"
                f"0x{self.instance2:08X}{self.instance_id:08X}"
            )
        return f"0x{self.type_id:08X}:0x{self.group_id:08X}:0x{self.instance_id:08X}"


@dataclass
class DBPFInfo:
    """Parsed metadata from a Sims 2 DBPF (.package) file."""

    is_valid_dbpf: bool = False
    major_version: int = 0
    minor_version: int = 0
    resource_count: int = 0
    has_mesh: bool = False          # Contains GMDC / CRES / SHPE / GMND
    has_gmdc: bool = False          # Specifically contains 3D geometry (GMDC)
    has_recolor: bool = False       # Contains TXTR / TXMT / MMAT
    has_cas: bool = False           # Contains GZPS / BINX / 3IDR (Hair/Clothes/Accessories/Genetics)
    has_mod_code: bool = False      # Contains BHAV / BCON / TTAB / OBJD
    is_wrong_game_version: bool = False  # DBPF v2.x (Sims 3 / Sims 4)
    error: Optional[str] = None
    type_counts: Dict[str, int] = field(default_factory=dict)
    conflict_keys: List[ResourceKey] = field(default_factory=list)

    @property
    def role_label(self) -> str:
        """Human-readable Vietnamese classification of the package contents."""
        if not self.is_valid_dbpf:
            return "Lỗi / Không phải DBPF"
        if self.is_wrong_game_version:
            return f"Sai bản game (DBPF v{self.major_version}.{self.minor_version})"
        if self.has_mod_code and not self.has_cas:
            return "Mod / Gameplay"
        if self.has_mesh and (self.has_recolor or self.has_cas):
            return "Mesh + Recolor"
        if self.has_mesh:
            return "Mesh 3D"
        if self.has_cas:
            return "CAS / Recolor (Không có Mesh)"
        if self.has_recolor:
            return "Recolor / Texture"
        if self.resource_count == 0:
            return "File rỗng"
        return "CC Khác"


@dataclass
class PackageInfo:
    """Metadata for a single .package file in the Downloads library."""

    path: Path
    relative_path: str
    name: str
    size_bytes: int
    modified_time: datetime
    created_time: datetime
    sha256: str
    dbpf: DBPFInfo
    detected_category: str = "Uncategorized"
    has_bad_filename: bool = False
    suggested_clean_name: Optional[str] = None
    filename_has_mesh_tag: bool = False


@dataclass
class DuplicateGroup:
    """Exact duplicate .package files sharing the same SHA-256 hash."""

    sha256: str
    size_bytes: int
    files: List[PackageInfo] = field(default_factory=list)

    @property
    def wasted_bytes(self) -> int:
        return self.size_bytes * max(0, len(self.files) - 1)


@dataclass
class SimilarNamePair:
    """Two distinct .package files with very similar names (potential duplicates/versions)."""

    file_a: PackageInfo
    file_b: PackageInfo
    similarity: float  # 0.0 to 1.0
    reason: str


@dataclass
class ArchiveItem:
    """Leftover archive file (.zip, .rar, .7z) found inside Downloads."""

    path: Path
    relative_path: str
    name: str
    extension: str
    size_bytes: int
    modified_time: datetime


@dataclass
class MeshWarning:
    """Potential missing-mesh or corrupt-package warning."""

    package: PackageInfo
    severity: str  # "HIGH", "MEDIUM", "INFO"
    reason: str
    suggestion: str


@dataclass
class ConflictGroup:
    """Multiple distinct .package files overriding the same DBPF resource key."""

    resource_key: ResourceKey
    type_name: str
    severity: str  # "HIGH" (BHAV/OBJD/TTAB/BCON), "MEDIUM" (GZPS/TXMT/TXTR/GMDC)
    packages: List[PackageInfo] = field(default_factory=list)


@dataclass
class FileOperationPreview:
    """Planned file move or rename (dry-run before execution)."""

    source: Path
    destination: Path
    operation: str  # "rename", "categorize", "quarantine"
    reason: str


@dataclass
class ScanResult:
    """Complete result of scanning a Sims 2 Downloads directory."""

    root_dir: Path
    scanned_at: datetime
    packages: List[PackageInfo] = field(default_factory=list)
    archives: List[ArchiveItem] = field(default_factory=list)
    duplicates: List[DuplicateGroup] = field(default_factory=list)
    similar_pairs: List[SimilarNamePair] = field(default_factory=list)
    mesh_warnings: List[MeshWarning] = field(default_factory=list)
    conflicts: List[ConflictGroup] = field(default_factory=list)
    other_files_count: int = 0
    hashed_bytes: int = 0   # bytes fully read for SHA-256 on this scan (cache misses only)
    total_bytes: int = 0

    @property
    def total_size_bytes(self) -> int:
        return sum(p.size_bytes for p in self.packages)

    @property
    def total_wasted_duplicate_bytes(self) -> int:
        return sum(g.wasted_bytes for g in self.duplicates)

    @property
    def bad_filename_count(self) -> int:
        return sum(1 for p in self.packages if p.has_bad_filename)
