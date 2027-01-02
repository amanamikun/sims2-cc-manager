"""Comprehensive test suite for Sims 2 CC & Mod Library Manager."""

from __future__ import annotations

import struct
import tempfile
import unittest
import zipfile
from pathlib import Path
from typing import List, Tuple

from sims2_cc_manager.archives import extract_archive
from sims2_cc_manager.dbpf import (
    TYPE_BHAV,
    TYPE_CRES,
    TYPE_GMDC,
    TYPE_GZPS,
    TYPE_TXMT,
    TYPE_TXTR,
    parse_dbpf,
)
from sims2_cc_manager.organizer import (
    clean_filename,
    execute_operations,
    preview_batch_rename,
    preview_categorize,
    preview_quarantine_duplicates,
    undo_last_batch,
)
from sims2_cc_manager.reporter import export_html_report, export_markdown_report
from sims2_cc_manager.scanner import scan_downloads


def make_dbpf_v1(
    path: Path,
    entries: List[Tuple[int, int, int, int]],
    payload: bytes = b"TEST_RESOURCE_DATA",
    use_24byte: bool = True,
) -> Path:
    """Create a valid synthetic Sims 2 DBPF v1.1 .package binary file."""
    header_size = 96
    data_offset = header_size
    index_offset = data_offset + len(payload)
    entry_size = 24 if use_24byte else 20
    index_size = len(entries) * entry_size
    index_minor = 2 if use_24byte else 1

    header = bytearray(header_size)
    header[0:4] = b"DBPF"
    struct.pack_into("<II", header, 4, 1, 1)  # major=1, minor=1
    struct.pack_into("<IIII", header, 32, 7, len(entries), index_offset, index_size)
    struct.pack_into("<I", header, 60, index_minor)

    index_buf = bytearray()
    for type_id, group_id, inst_id, inst2 in entries:
        if use_24byte:
            index_buf += struct.pack("<IIIIII", type_id, group_id, inst_id, inst2, data_offset, len(payload))
        else:
            index_buf += struct.pack("<IIIII", type_id, group_id, inst_id, data_offset, len(payload))

    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(bytes(header) + payload + bytes(index_buf))
    return path


def make_dbpf_v2(path: Path) -> Path:
    """Create a synthetic Sims 3/4 DBPF v2.1 header."""
    header = bytearray(96)
    header[0:4] = b"DBPF"
    struct.pack_into("<II", header, 4, 2, 1)
    path.write_bytes(bytes(header))
    return path


class TestSims2CCManager(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_dbpf_parsing_mesh_cas_mod_and_errors(self) -> None:
        mesh_file = make_dbpf_v1(
            self.root / "MESH_MikuHair.package",
            [(TYPE_GMDC, 0x1C050000, 0x00000001, 0), (TYPE_CRES, 0x1C050000, 0x00000002, 0)],
        )
        cas_file = make_dbpf_v1(
            self.root / "AnimeDress_Recolor.package",
            [(TYPE_GZPS, 0x7F000001, 0x00000010, 0), (TYPE_TXTR, 0x7F000001, 0x00000011, 0)],
            use_24byte=False,
        )
        sims4_file = make_dbpf_v2(self.root / "WrongGame_Sims4.package")
        corrupt_file = self.root / "Corrupt.package"
        corrupt_file.write_bytes(b"PK\x03\x04fake_zip_renamed_to_package" + b"\x00" * 100)

        m_info = parse_dbpf(mesh_file)
        self.assertTrue(m_info.is_valid_dbpf)
        self.assertTrue(m_info.has_mesh)
        self.assertTrue(m_info.has_gmdc)
        self.assertFalse(m_info.has_cas)

        c_info = parse_dbpf(cas_file)
        self.assertTrue(c_info.is_valid_dbpf)
        self.assertTrue(c_info.has_cas)
        self.assertTrue(c_info.has_recolor)
        self.assertFalse(c_info.has_mesh)

        s4_info = parse_dbpf(sims4_file)
        self.assertTrue(s4_info.is_valid_dbpf)
        self.assertTrue(s4_info.is_wrong_game_version)

        bad_info = parse_dbpf(corrupt_file)
        self.assertFalse(bad_info.is_valid_dbpf)
        self.assertIn(".zip", bad_info.error or "")

    def test_clean_filename(self) -> None:
        self.assertEqual(
            clean_filename("[Creator!]   Tóc Anime  (Miku)   #1.package"),
            "Creator_Toc_Anime_Miku_1.package",
        )
        self.assertEqual(clean_filename("M_Sakura_Hair.package"), "M_Sakura_Hair.package")

    def test_full_scan_duplicates_similar_missing_mesh_conflicts_and_reports(self) -> None:
        # 1. Paired Hair Mesh + Recolor (should NOT warn missing mesh)
        make_dbpf_v1(
            self.root / "MESH_SakuraHair.package",
            [(TYPE_GMDC, 0x1C050000, 0x00000101, 0)],
            payload=b"MESH_SAKURA",
        )
        make_dbpf_v1(
            self.root / "SakuraHair_Pink_Recolor.package",
            [(TYPE_GZPS, 0x7F111111, 0x00000201, 0), (TYPE_TXTR, 0x7F111111, 0x00000202, 0)],
            payload=b"REC_SAKURA_PINK",
        )

        # 2. Orphan CAS anime clothes without any matching mesh (SHOULD warn HIGH missing mesh)
        make_dbpf_v1(
            self.root / "[Neko] Anime Maid Dress!!.package",
            [(TYPE_GZPS, 0x7F222222, 0x00000301, 0), (TYPE_TXMT, 0x7F222222, 0x00000302, 0)],
            payload=b"ORPHAN_MAID",
        )

        # 3. Exact duplicate of SakuraHair_Pink_Recolor
        make_dbpf_v1(
            self.root / "sub" / "SakuraHair_Pink_Copy.package",
            [(TYPE_GZPS, 0x7F111111, 0x00000201, 0), (TYPE_TXTR, 0x7F111111, 0x00000202, 0)],
            payload=b"REC_SAKURA_PINK",
        )

        # 4. Similar filename (different bytes -> not exact duplicate, caught as similar!)
        make_dbpf_v1(
            self.root / "MMD_Hatsune_Miku_v1.package",
            [(TYPE_GMDC, 0x1C050000, 0x00000401, 0)],
            payload=b"MIKU_V1",
        )
        make_dbpf_v1(
            self.root / "MMD_Hatsune_Miku_v2.package",
            [(TYPE_GMDC, 0x1C050000, 0x00000402, 0)],
            payload=b"MIKU_V2",
        )

        # 5. Conflicting Gameplay Mods (same BHAV TGI resource key, different content)
        make_dbpf_v1(
            self.root / "Mod_NoAutonomousPhone_A.package",
            [(TYPE_BHAV, 0x7F999999, 0x00001001, 0)],
            payload=b"MOD_A",
        )
        make_dbpf_v1(
            self.root / "Mod_PhoneFix_B.package",
            [(TYPE_BHAV, 0x7F999999, 0x00001001, 0)],
            payload=b"MOD_B",
        )

        # 6. Leftover ZIP archive containing a .package + attempted zip-slip entry
        zip_path = self.root / "ForgottenPack.zip"
        with zipfile.ZipFile(zip_path, "w") as zf:
            zf.writestr("InsideZip.package", b"DBPF" + b"\x00" * 92)
            zf.writestr("../evil_escape.txt", b"should be skipped")

        res = scan_downloads(self.root, cache_path=self.root.parent / f"{self.root.name}_cache.json")

        self.assertEqual(len(res.packages), 8)
        self.assertEqual(len(res.archives), 1)
        self.assertEqual(len(res.duplicates), 1)
        self.assertGreaterEqual(len(res.similar_pairs), 1)
        self.assertEqual(len(res.conflicts), 1)
        self.assertEqual(res.conflicts[0].severity, "HIGH")

        # Only the orphan Anime Maid Dress should trigger a missing-mesh warning
        warn_names = [w.package.name for w in res.mesh_warnings]
        self.assertIn("[Neko] Anime Maid Dress!!.package", warn_names)
        self.assertNotIn("SakuraHair_Pink_Recolor.package", warn_names)

        # Test safe ZIP extraction + backup + zip-slip protection
        ok, _msg = extract_archive(res.archives[0], self.root, backup_original=True)
        self.assertTrue(ok)
        self.assertTrue((self.root / "ForgottenPack" / "InsideZip.package").exists())
        self.assertFalse((self.root.parent / "evil_escape.txt").exists())
        self.assertTrue((self.root / "_Extracted_Archives_Backup" / "ForgottenPack.zip").exists())

        # Test Batch Rename + Undo
        history_file = self.root / ".undo.json"
        renames = preview_batch_rename(res.packages)
        self.assertTrue(any(op.source.name == "[Neko] Anime Maid Dress!!.package" for op in renames))
        done_count, errs = execute_operations(renames, history_file=history_file)
        self.assertEqual(errs, [])
        self.assertEqual(done_count, len(renames))
        self.assertTrue((self.root / "Neko_Anime_Maid_Dress.package").exists())

        reverted, u_errs = undo_last_batch(history_file)
        self.assertEqual(u_errs, [])
        self.assertEqual(reverted, done_count)
        self.assertTrue((self.root / "[Neko] Anime Maid Dress!!.package").exists())

        # Test Auto-Categorize + Undo
        cat_ops = preview_categorize(self.root, res.packages)
        self.assertTrue(any(op.destination.parent.name == "MMD" for op in cat_ops))
        c_count, c_errs = execute_operations(cat_ops, history_file=history_file)
        self.assertEqual(c_errs, [])
        self.assertGreater(c_count, 0)
        undo_last_batch(history_file)

        # Test Quarantine duplicates
        q_ops = preview_quarantine_duplicates(self.root, res.duplicates)
        self.assertEqual(len(q_ops), 1)
        q_count, q_errs = execute_operations(q_ops, history_file=history_file)
        self.assertEqual(q_errs, [])
        self.assertEqual(q_count, 1)

        # Test HTML and Markdown report generation
        html_file = export_html_report(res, self.root / "report.html")
        md_file = export_markdown_report(res, self.root / "report.md")
        self.assertIn("Sims 2 CC &amp; Mod Library Report", html_file.read_text(encoding="utf-8"))
        self.assertIn("Báo Cáo Kho CC & Mod", md_file.read_text(encoding="utf-8"))

    def test_unique_size_files_skip_hashing_and_cache_reuse(self) -> None:
        make_dbpf_v1(self.root / "A.package", [(TYPE_GMDC, 1, 1, 0)], payload=b"x" * 10)
        make_dbpf_v1(self.root / "B.package", [(TYPE_GMDC, 1, 2, 0)], payload=b"y" * 20)
        big = b"z" * 200_000
        make_dbpf_v1(self.root / "Big1.package", [(TYPE_GMDC, 1, 3, 0)], payload=big)
        make_dbpf_v1(self.root / "sub" / "Big2.package", [(TYPE_GMDC, 1, 3, 0)], payload=big)
        cache = self.root.parent / f"{self.root.name}_c2.json"
        try:
            res = scan_downloads(self.root, cache_path=cache)
            by_name = {p.name: p for p in res.packages}
            self.assertEqual(by_name["A.package"].sha256, "")
            self.assertEqual(by_name["B.package"].sha256, "")
            self.assertEqual(len(res.duplicates), 1)
            self.assertEqual(res.hashed_bytes, 2 * by_name["Big1.package"].size_bytes)
            # Same-TGI identical copies must not be reported as a conflict
            self.assertEqual(res.conflicts, [])

            res2 = scan_downloads(self.root, cache_path=cache)
            self.assertEqual(res2.hashed_bytes, 0)
            self.assertEqual(len(res2.duplicates), 1)
        finally:
            cache.unlink(missing_ok=True)

    def test_scan_cancel(self) -> None:
        import threading

        from sims2_cc_manager.scanner import ScanCancelled

        make_dbpf_v1(self.root / "A.package", [(TYPE_GMDC, 1, 1, 0)])
        ev = threading.Event()
        ev.set()
        with self.assertRaises(ScanCancelled):
            scan_downloads(self.root, cancel_event=ev, use_cache=False)

    def test_updater_version_and_release_check(self) -> None:
        import io
        import json
        from unittest.mock import patch

        from sims2_cc_manager.updater import check_github_release, parse_version

        self.assertEqual(parse_version("v1.2.3"), (1, 2, 3))
        self.assertGreater(parse_version("v1.0.1"), parse_version("1.0.0"))

        payload = json.dumps(
            {
                "tag_name": "v1.1.0",
                "name": "Sims 2 CC Manager v1.1.0",
                "html_url": "https://github.com/amanamikun/sims2-cc-manager/releases/tag/v1.1.0",
                "assets": [
                    {
                        "name": "Sims2CCManager.exe",
                        "browser_download_url": "https://github.com/amanamikun/sims2-cc-manager/releases/download/v1.1.0/Sims2CCManager.exe",
                    }
                ],
            }
        ).encode("utf-8")

        class _FakeResp(io.BytesIO):
            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

        with patch("urllib.request.urlopen", side_effect=lambda *a, **kw: _FakeResp(payload)):
            res = check_github_release("amanamikun/sims2-cc-manager", "1.0.0")
            self.assertTrue(res.has_update)
            self.assertEqual(res.latest_version, "1.1.0")
            self.assertTrue((res.exe_download_url or "").endswith("Sims2CCManager.exe"))

            same = check_github_release("amanamikun/sims2-cc-manager", "1.1.0")
            self.assertFalse(same.has_update)

    def test_gui_initialization(self) -> None:
        from sims2_cc_manager.gui import Sims2CCManagerApp, _resource_path

        self.assertTrue(_resource_path("assets/app.ico").is_file())
        app = Sims2CCManagerApp(initial_dir=str(self.root))
        try:
            app.update_idletasks()
            self.assertEqual(app.dir_var.get(), str(self.root))
        finally:
            app.destroy()


if __name__ == "__main__":
    unittest.main()
