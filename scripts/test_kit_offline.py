#!/usr/bin/env python3
"""Offline test suite for ZVE10-Pico-Recovery-Kit (tests FatImage, sparse, safety guards & mocked Fastboot)."""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import struct
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

SCRIPTS_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(SCRIPTS_DIR))

import _kit_common as kc  # noqa: E402
import backup_fastboot as bf  # noqa: E402
import diagnose_and_backup as dab  # noqa: E402
import flash_partition as fp  # noqa: E402
import recover_nflasha2 as rn  # noqa: E402
from fat_image import FatImage  # noqa: E402


class _FakeFastbootDevice:
    def __init__(self, parts: dict[str, bytes]):
        self.parts = {k: bytearray(v) for k, v in parts.items()}
        self.staged = b""
        self.rebooted = False
        self.closed = False

    def close(self) -> None:
        self.closed = True

    def command(self, cmd: str):
        if cmd == "oem emmc-init":
            return b"OKAY", b"", []
        if cmd.startswith("getvar:partition-size:"):
            p = cmd.split(":")[-1]
            if p in self.parts:
                return b"OKAY", f"{len(self.parts[p]):#x}".encode("ascii"), []
            return b"FAIL", b"unknown", []
        raise AssertionError(f"Unexpected command: {cmd}")

    def require(self, cmd: str):
        if cmd == "getvar:version-bootloader":
            return b"zve10-s2-v1", []
        if cmd == "getvar:serialno":
            return b"ZVE10-fastboot", []
        if cmd.startswith("getvar:partition-size:"):
            p = cmd.split(":")[-1]
            return f"{len(self.parts[p]):#x}".encode("ascii"), []
        if cmd == "oem partition":
            infos = []
            off = 0
            for nm, buf in self.parts.items():
                dev = 1 if nm == "nflashaB0" else (2 if nm == "nflashaB1" else 0)
                infos.append(f"{nm} start={off:08x} size={len(buf):08x} dev={dev:08x}")
                off += len(buf)
            return b"", infos
        if cmd.startswith("flash:"):
            part = cmd.split(":", 1)[1]
            self._apply_sparse(part, self.staged)
            return b"", []
        if cmd == "reboot":
            self.rebooted = True
            return b"", []
        raise AssertionError(f"Unexpected require: {cmd}")

    def _apply_sparse(self, part: str, pkt: bytes) -> None:
        _, _, _, _, _, blk_sz, _, total_chks, _ = struct.unpack("<IHHHHIIII", pkt[:28])
        pos = 28
        cur = 0
        for _ in range(total_chks):
            ctype, _, cblks, _ = struct.unpack("<HHII", pkt[pos : pos + 12])
            pos += 12
            if ctype == kc.CHUNK_SKIP:
                cur += cblks
            elif ctype == kc.CHUNK_RAW:
                n = cblks * blk_sz
                self.parts[part][cur * blk_sz : (cur + cblks) * blk_sz] = pkt[pos : pos + n]
                pos += n
                cur += cblks

    def fetch(self, name: str, size: int) -> bytes:
        return bytes(self.parts[name][:size])


class TestRecoveryKitOffline(unittest.TestCase):
    def test_recover_self_test_and_fsck_on_macos(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            orig_p = tmp / "orig.bin"
            restored_p = tmp / "restored.bin"
            orig_p.write_bytes(rn._create_synthetic_fat12())
            rn.patch_nflasha2_image(orig_p, restored_p)

            fat = FatImage.from_bytes(restored_p.read_bytes())
            self.assertEqual(fat.read_file("mode/dmode"), b"3\n")
            self.assertEqual(fat.read_file("mode/preload"), b"")
            self.assertEqual(fat.read_file("kemco.txt"), b"kemco\r\nwarm.mode=2\r\nwarm.tmo=100000\r\n")

            if sys.platform == "darwin" and shutil.which("fsck_msdos"):
                proc = subprocess.run(["fsck_msdos", "-n", str(restored_p)], capture_output=True, text=True)
                self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)

            # Verify explicit --kemco-orig fallback works and missing backup raises ValueError on corrupted kemco.txt
            corrupt_orig = tmp / "corrupt_orig.bin"
            corrupt_out = tmp / "corrupt_restored.bin"
            f_bad = FatImage.from_bytes(rn._create_synthetic_fat12())
            f_bad.write_file("kemco.txt", b"CORRUPTED_DATA")
            corrupt_orig.write_bytes(f_bad.to_bytes())
            with self.assertRaises(ValueError):
                rn.patch_nflasha2_image(corrupt_orig, corrupt_out)
            user_kemco = tmp / "user_kemco.txt"
            user_kemco.write_bytes(b"kemco\r\nwarm.mode=2\r\n")
            rn.patch_nflasha2_image(corrupt_orig, corrupt_out, kemco_orig_path=user_kemco)
            f_fb = FatImage.from_bytes(corrupt_out.read_bytes())
            self.assertEqual(f_fb.read_file("kemco.txt"), b"kemco\r\nwarm.mode=2\r\n")

    def test_recover_nflasha2_full_mock_pipeline(self) -> None:
        sys.path.insert(0, str(kc.HOST_DIR))
        import bootstrap as bs  # noqa: E402
        import restore_rescue as rr  # noqa: E402

        synth = rn._create_synthetic_fat12()
        fake = _FakeFastbootDevice({"nflasha2": synth})
        with tempfile.TemporaryDirectory() as td:
            bak_dir = Path(td) / "baks"
            with (
                mock.patch.object(bs, "wait_for_device", return_value=object()),
                mock.patch.object(bs, "Device", return_value=fake),
                mock.patch.object(bs, "verify", return_value=b"s1"),
                mock.patch.object(bs, "verify_stage2", return_value="zve10-s2-v1"),
                mock.patch.object(bs, "download", side_effect=lambda dev, pkt: setattr(dev, "staged", pkt)),
                mock.patch.object(rr, "fetch", side_effect=lambda dev, nm, sz: dev.fetch(nm, sz)),
            ):
                rc = rn.run_hardware_recovery(kemco_orig_path=None, no_reboot=False, backup_dir=bak_dir)
            self.assertEqual(rc, 0)
            self.assertTrue(fake.rebooted)
            self.assertTrue(fake.closed)
            live_fat = FatImage.from_bytes(bytes(fake.parts["nflasha2"]))
            self.assertEqual(live_fat.read_file("mode/dmode"), b"3\n")
            self.assertEqual(live_fat.read_file("mode/preload"), b"")
            self.assertIn(b"warm.mode=2", live_fat.read_file("kemco.txt"))

    def test_diagnose_and_backup_mocked(self) -> None:
        sys.path.insert(0, str(kc.HOST_DIR))
        import bootstrap as bs  # noqa: E402
        import restore_rescue as rr  # noqa: E402

        parts = {
            "nflasha2": rn._create_synthetic_fat12(),
            "nflasha5": b"WBI1" + b"\x00" * 4092,
        }
        fake = _FakeFastbootDevice(parts)
        with tempfile.TemporaryDirectory() as td:
            out_dir = Path(td) / "diag"
            with (
                mock.patch.object(bs, "wait_for_device", return_value=object()),
                mock.patch.object(bs, "Device", return_value=fake),
                mock.patch.object(bs, "verify", return_value=b"s1"),
                mock.patch.object(bs, "verify_stage2", return_value="zve10-s2-v1"),
                mock.patch.object(rr, "fetch", side_effect=lambda dev, nm, sz: dev.fetch(nm, sz)),
                mock.patch.object(sys, "argv", ["diagnose_and_backup.py", "--out-dir", str(out_dir)]),
            ):
                rc = dab.main()
            self.assertEqual(rc, 0)
            rep = (out_dir / "diagnosis_report.txt").read_text(encoding="utf-8")
            self.assertIn("mode/dmode", rep)
            self.assertIn("warm.mode=0", rep)
            self.assertIn("WBI1", rep)

    def test_backup_and_flash_partition_guards(self) -> None:
        sys.path.insert(0, str(kc.HOST_DIR))
        import bootstrap as bs  # noqa: E402
        import restore_rescue as rr  # noqa: E402

        # Protected partitions blocked
        for bad in ("nflashaB0", "nflashaB1", "nflasha"):
            with mock.patch.object(sys, "argv", ["flash_partition.py", "--partition", bad, "--image", "x.bin"]):
                with self.assertRaises(SystemExit):
                    fp.main()

        parts = {
            "nflasha2": b"\x11" * (130 * 4096),
            "nflasha3": b"\x22" * (130 * 4096),
            "nflasha5": b"\x33" * 4096,
            "nflasha7": b"\x44" * 4096,
            "nflasha10": b"\x55" * 4096,
            "nflasha11": b"\x66" * 4096,
        }
        fake = _FakeFastbootDevice(parts)
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            bak = tmp / "fb_bak"
            with (
                mock.patch.object(bs, "wait_for_device", return_value=object()),
                mock.patch.object(bs, "Device", return_value=fake),
                mock.patch.object(bs, "verify", return_value=b"s1"),
                mock.patch.object(bs, "verify_stage2", return_value="zve10-s2-v1"),
                mock.patch.object(rr, "fetch", side_effect=lambda dev, nm, sz: dev.fetch(nm, sz)),
                mock.patch.object(sys, "argv", ["backup_fastboot.py", "--mode", "critical", "--out-dir", str(bak)]),
            ):
                self.assertEqual(bf.main(), 0)
            self.assertTrue((bak / "SHA256SUMS").is_file())
            self.assertEqual(len(json.loads((bak / "partition-layout.json").read_text())["partitions"]), 6)

            new_n3 = tmp / "n3.bin"
            new_n3_bytes = b"\x77" * (130 * 4096)
            new_n3.write_bytes(new_n3_bytes)
            with (
                mock.patch.object(fp, "DEFAULT_BACKUP_DIR", tmp / "prebak"),
                mock.patch.object(bs, "wait_for_device", return_value=object()),
                mock.patch.object(bs, "Device", return_value=fake),
                mock.patch.object(bs, "verify", return_value=b"s1"),
                mock.patch.object(bs, "verify_stage2", return_value="zve10-s2-v1"),
                mock.patch.object(bs, "download", side_effect=lambda dev, pkt: setattr(dev, "staged", pkt)),
                mock.patch.object(rr, "fetch", side_effect=lambda dev, nm, sz: dev.fetch(nm, sz)),
                mock.patch.object(sys, "argv", ["flash_partition.py", "--partition", "nflasha3", "--image", str(new_n3), "--reboot"]),
            ):
                self.assertEqual(fp.main(), 0)
            self.assertEqual(bytes(fake.parts["nflasha3"]), new_n3_bytes)


if __name__ == "__main__":
    unittest.main(verbosity=2)
