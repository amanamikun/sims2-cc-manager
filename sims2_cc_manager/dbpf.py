"""The Sims 2 DBPF (.package) binary header & index parser.

Parses DBPF v1.x files directly using Python's struct module without
reading full resource payloads, making it fast enough for thousands of CC files.
"""

from __future__ import annotations

import struct
from pathlib import Path
from typing import Dict, List

from .models import DBPFInfo, ResourceKey

# Core Sims 2 DBPF Resource Type IDs
TYPE_GMDC = 0xAC4F8687  # Geometric Data Container (3D Mesh)
TYPE_GMND = 0x7BA3838C  # Geometric Node
TYPE_SHPE = 0xFC6EB1F7  # Shape
TYPE_CRES = 0xE519C933  # Resource Node

TYPE_TXTR = 0x1C4A276C  # Texture Image
TYPE_TXMT = 0x49596978  # Material Definition
TYPE_MMAT = 0x4C697E5A  # Material Override (Object Recolor)
TYPE_LIFO = 0xED534136  # Large Image File

TYPE_GZPS = 0xEBCF3E27  # Property Set (CAS Hair/Clothes/Accessories/Makeup)
TYPE_BINX = 0x0C560F39  # Binary Index
TYPE_3IDR = 0xAC506764  # 3D ID Referencing File
TYPE_XMOL = 0x0C1FE246  # Mesh Overlay XML
TYPE_XTOL = 0x2C1FD8A1  # Texture Overlay XML

TYPE_BHAV = 0x42484156  # SimAntics Behavior Function (Gameplay Mod)
TYPE_BCON = 0x42434F4E  # Behavior Constant
TYPE_OBJD = 0x4F424A44  # Object Data
TYPE_OBJF = 0x4F424A66  # Object Function Table
TYPE_TTAB = 0x54544142  # Pie Menu Functions
TYPE_TTAS = 0x54544173  # Pie Menu Strings
TYPE_STR  = 0x53545223  # Text Lists
TYPE_GLOB = 0x474C4F42  # Semi-Global File
TYPE_CTSS = 0x43545353  # Catalog Description

TYPE_DIR  = 0xE86B1EEF  # DBPF Compressed Directory (always ignore for conflicts)

MESH_TYPES = {TYPE_GMDC, TYPE_GMND, TYPE_SHPE, TYPE_CRES}
RECOLOR_TYPES = {TYPE_TXTR, TYPE_TXMT, TYPE_MMAT, TYPE_LIFO}
CAS_TYPES = {TYPE_GZPS, TYPE_BINX, TYPE_3IDR, TYPE_XMOL, TYPE_XTOL}
MOD_CODE_TYPES = {TYPE_BHAV, TYPE_BCON, TYPE_OBJD, TYPE_OBJF, TYPE_TTAB}

# Resource types worth tracking for mod/CC override conflicts
HIGH_CONFLICT_TYPES = {TYPE_BHAV, TYPE_BCON, TYPE_OBJD, TYPE_OBJF, TYPE_TTAB, TYPE_GLOB}
TRACKED_CONFLICT_TYPES = HIGH_CONFLICT_TYPES | {
    TYPE_GZPS,
    TYPE_GMDC,
    TYPE_TXTR,
    TYPE_TXMT,
    TYPE_MMAT,
    TYPE_STR,
}

TYPE_NAMES: Dict[int, str] = {
    TYPE_GMDC: "GMDC (3D Mesh)",
    TYPE_GMND: "GMND",
    TYPE_SHPE: "SHPE",
    TYPE_CRES: "CRES",
    TYPE_TXTR: "TXTR (Texture)",
    TYPE_TXMT: "TXMT (Material)",
    TYPE_MMAT: "MMAT (Recolor)",
    TYPE_LIFO: "LIFO",
    TYPE_GZPS: "GZPS (CAS)",
    TYPE_BINX: "BINX",
    TYPE_3IDR: "3IDR",
    TYPE_XMOL: "XMOL",
    TYPE_XTOL: "XTOL",
    TYPE_BHAV: "BHAV (Mod Code)",
    TYPE_BCON: "BCON (Tuning)",
    TYPE_OBJD: "OBJD (Object)",
    TYPE_OBJF: "OBJF",
    TYPE_TTAB: "TTAB (Pie Menu)",
    TYPE_TTAS: "TTAs",
    TYPE_STR: "STR#",
    TYPE_GLOB: "GLOB",
    TYPE_CTSS: "CTSS",
    TYPE_DIR: "DIR",
}

# Max index entries to inspect per package to guard against malformed headers
MAX_INDEX_ENTRIES = 100_000
DBPF_HEADER_SIZE = 96


def get_type_name(type_id: int) -> str:
    return TYPE_NAMES.get(type_id, f"0x{type_id:08X}")


def parse_dbpf(file_path: Path) -> DBPFInfo:
    """Parse a DBPF .package header and index table safely."""
    info = DBPFInfo()
    try:
        file_size = file_path.stat().st_size
    except OSError as exc:
        info.error = f"Không đọc được file: {exc}"
        return info

    if file_size == 0:
        info.error = "File rỗng (0 bytes)"
        return info

    if file_size < DBPF_HEADER_SIZE:
        info.error = f"File quá nhỏ ({file_size} bytes), không đủ header DBPF"
        return info

    try:
        with file_path.open("rb") as fh:
            header = fh.read(DBPF_HEADER_SIZE)
            magic = header[:4]
            if magic != b"DBPF":
                # Check common misnamed archive headers for helpful diagnostics
                if magic.startswith(b"PK\x03\x04"):
                    info.error = "Đây là file .zip bị đổi đuôi thành .package!"
                elif magic.startswith(b"Rar!"):
                    info.error = "Đây là file .rar bị đổi đuôi thành .package!"
                elif header[:6] == b"7z\xbc\xaf\x27\x1c":
                    info.error = "Đây là file .7z bị đổi đuôi thành .package!"
                else:
                    info.error = "Header không phải DBPF (có thể bị hỏng hoặc không phải CC Sims)"
                return info

            (
                major_ver,
                minor_ver,
            ) = struct.unpack_from("<II", header, 4)
            info.is_valid_dbpf = True
            info.major_version = major_ver
            info.minor_version = minor_ver

            # DBPF v2.x is used by The Sims 3 and The Sims 4 — incompatible with Sims 2!
            if major_ver >= 2:
                info.is_wrong_game_version = True
                info.error = (
                    f"DBPF v{major_ver}.{minor_ver} (có thể là CC của The Sims 3/4, "
                    "sẽ làm lỗi hoặc không chạy trên The Sims 2)"
                )
                return info

            (
                _index_major,
                index_count,
                index_offset,
                index_size,
            ) = struct.unpack_from("<IIII", header, 32)
            (index_minor,) = struct.unpack_from("<I", header, 60)

            info.resource_count = index_count
            if index_count == 0:
                return info

            if index_count > MAX_INDEX_ENTRIES:
                info.error = f"Số lượng resource bất thường ({index_count})"
                return info

            # Determine entry size: 24 bytes (with Instance2) or 20 bytes (without)
            if index_size == index_count * 24:
                entry_size = 24
            elif index_size == index_count * 20:
                entry_size = 20
            elif index_minor >= 2:
                entry_size = 24
            else:
                entry_size = 20

            needed_bytes = index_count * entry_size
            if index_offset + needed_bytes > file_size:
                info.error = "Bảng index DBPF bị cắt cụt (file có thể tải chưa xong hoặc bị lỗi)"
                return info

            fh.seek(index_offset)
            index_data = fh.read(needed_bytes)

            type_counts: Dict[str, int] = {}
            conflict_keys: List[ResourceKey] = []

            if entry_size == 24:
                entry_struct = struct.Struct("<IIIIII")
                for offset in range(0, needed_bytes, 24):
                    type_id, group_id, inst_id, inst2, _res_off, _res_sz = entry_struct.unpack_from(
                        index_data, offset
                    )
                    _record_entry(info, type_counts, conflict_keys, type_id, group_id, inst_id, inst2)
            else:
                entry_struct = struct.Struct("<IIIII")
                for offset in range(0, needed_bytes, 20):
                    type_id, group_id, inst_id, _res_off, _res_sz = entry_struct.unpack_from(
                        index_data, offset
                    )
                    _record_entry(info, type_counts, conflict_keys, type_id, group_id, inst_id, 0)

            info.type_counts = type_counts
            info.conflict_keys = conflict_keys
            return info

    except OSError as exc:
        info.error = f"Lỗi đọc file: {exc}"
        return info


def _record_entry(
    info: DBPFInfo,
    type_counts: Dict[str, int],
    conflict_keys: List[ResourceKey],
    type_id: int,
    group_id: int,
    inst_id: int,
    inst2: int,
) -> None:
    if type_id == TYPE_DIR:
        return

    t_name = get_type_name(type_id)
    type_counts[t_name] = type_counts.get(t_name, 0) + 1

    if type_id == TYPE_GMDC:
        info.has_gmdc = True
        info.has_mesh = True
    elif type_id in MESH_TYPES:
        info.has_mesh = True

    if type_id in RECOLOR_TYPES:
        info.has_recolor = True
    if type_id in CAS_TYPES:
        info.has_cas = True
    if type_id in MOD_CODE_TYPES:
        info.has_mod_code = True

    if type_id in TRACKED_CONFLICT_TYPES:
        # Ignore local group 0xFFFFFFFF for non-gameplay resources (unique per package)
        if group_id == 0xFFFFFFFF and type_id not in HIGH_CONFLICT_TYPES:
            return
        conflict_keys.append(ResourceKey(type_id, group_id, inst_id, inst2))
