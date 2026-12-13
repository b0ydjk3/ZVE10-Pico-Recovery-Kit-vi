#!/usr/bin/env python3
"""
Công cụ chẩn đoán & sao lưu CHỈ ĐỌC 100% cho Sony ZV-E10 (macOS & Windows):
Đọc nflasha2 (/setting), nflasha11 (/log), nflasha10 (/tmp), 4 KB đầu nflasha5 (WBI1),
bảng phân vùng (oem partition), và xuất file diagnosis_report.txt dễ đọc.
"""
from __future__ import annotations

import argparse
import hashlib
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

from _kit_common import DEFAULT_BACKUP_DIR, HOST_DIR, STAGE2_BIN, install_libusb_shim, open_stage2_fastboot  # noqa: E402
from fat_image import FatImage  # noqa: E402


def inspect_fat_bytes_readonly(raw: bytes, filename: str, label: str) -> list[str]:
    lines = [f"--- Nội dung {label} ({filename}, {len(raw):,} B) ---"]
    try:
        fat = FatImage.from_bytes(raw)
        for rel_path, sz in fat.list_files():
            lines.append(f"  - {rel_path} ({sz:,} B)")
        for interesting in (
            "mode/dmode",
            "mode/preload",
            "kemco.txt",
            "zve10plugin.log",
            "zvp_mtf.log",
            "zvp_w0.log",
        ):
            if fat.exists(interesting):
                data = fat.read_file(interesting)
                if interesting == "kemco.txt":
                    warm = [ln for ln in data.decode("utf-8", "replace").splitlines() if ln.startswith("warm.")]
                    lines.append(f"  * kemco.txt warm flags: {warm}")
                else:
                    preview = data[-2000:].decode("utf-8", "replace").strip()
                    lines.append(f"  * [{interesting}]:\n{preview}")
    except Exception as exc:
        lines.append(f"  [!] Không đọc được cấu trúc FAT ({exc})")
    return lines


def main() -> int:
    ap = argparse.ArgumentParser(description="Chẩn đoán và sao lưu chỉ đọc ZV-E10 qua Fastboot")
    ap.add_argument("--full-backup", action="store_true", help="Sao lưu thêm toàn bộ nflasha5, nflasha7, nflasha3, nflasha15")
    ap.add_argument("--out-dir", type=Path, default=None, help="Thư mục lưu báo cáo & ảnh sao lưu")
    args = ap.parse_args()

    install_libusb_shim()
    if str(HOST_DIR) not in sys.path:
        sys.path.insert(0, str(HOST_DIR))
    import bootstrap as bs  # type: ignore
    import restore_rescue as rr  # type: ignore

    expected_stage1 = bs.verify()
    stage2_blob = STAGE2_BIN.read_bytes()
    expected_identity = bs.verify_stage2(stage2_blob, STAGE2_BIN.with_suffix(".elf"), allow_writer=True)

    out_dir = args.out_dir or (DEFAULT_BACKUP_DIR / time.strftime("diag_%Y%m%d_%H%M%S"))
    out_dir.mkdir(parents=True, exist_ok=True)
    report_lines: list[str] = [f"Báo cáo chẩn đoán Sony ZV-E10 ({time.strftime('%Y-%m-%d %H:%M:%S')})"]

    print("[1/4] Đang chờ máy ảnh ở chế độ Fastboot USB (18D1:4EE0, tối đa 60 giây)...", flush=True)
    dev = open_stage2_fastboot(bs, stage2_blob, expected_stage1, expected_identity, timeout=60.0)
    try:
        print("[2/4] Đang đọc bảng phân vùng (oem partition)...", flush=True)
        _, pt_infos = dev.require("oem partition")
        report_lines.append("=== Bảng phân vùng (oem partition) ===")
        report_lines.extend(f"  {ln}" for ln in pt_infos)

        part_sizes: dict[str, int] = {}
        for name in ("nflasha2", "nflasha10", "nflasha11", "nflasha5", "nflasha7", "nflasha3", "nflasha15"):
            tag, sz_body, _ = dev.command(f"getvar:partition-size:{name}")
            if tag == b"OKAY" and sz_body.startswith(b"0x"):
                part_sizes[name] = int(sz_body, 16)

        print("[3/4] Đang đọc nflasha2 (/setting), nflasha11 (/log), nflasha10 (/tmp) và đầu WBI1 (nflasha5)...", flush=True)
        for name, label in (("nflasha2", "/setting"), ("nflasha11", "/log"), ("nflasha10", "/tmp")):
            sz = part_sizes.get(name)
            if not sz:
                report_lines.append(f"[!] Không tìm thấy kích thước {name}")
                continue
            print(f"      Đang đọc {name} ({sz:,} B)...", flush=True)
            data = rr.fetch(dev, name, sz)
            sha = hashlib.sha256(data).hexdigest()
            (out_dir / f"{name}.bin").write_bytes(data)
            report_lines.append(f"{name}: {sz:,} B, SHA256={sha}")
            report_lines.extend(inspect_fat_bytes_readonly(data, f"{name}.bin", label))

        if "nflasha5" in part_sizes:
            hdr = rr.fetch(dev, "nflasha5", 4096)
            (out_dir / "nflasha5_wbi_head_4k.bin").write_bytes(hdr)
            report_lines.append(f"nflasha5 WBI1 magic={hdr[:4]!r}, head16={hdr[:16].hex()}")

        if args.full_backup:
            print("[4/4] Đang sao lưu bổ sung toàn bộ nflasha5, nflasha7, nflasha3, nflasha15...", flush=True)
            for name in ("nflasha5", "nflasha7", "nflasha3", "nflasha15"):
                sz = part_sizes.get(name)
                if not sz:
                    continue
                print(f"      Đang đọc {name} ({sz // (1024*1024)} MB)...", flush=True)
                data = rr.fetch(dev, name, sz)
                sha = hashlib.sha256(data).hexdigest()
                (out_dir / f"{name}.bin").write_bytes(data)
                report_lines.append(f"FULL_BACKUP {name}: {sz:,} B, SHA256={sha}")
        else:
            print("[4/4] Đang xuất báo cáo chẩn đoán...", flush=True)

        report_path = out_dir / "diagnosis_report.txt"
        report_path.write_text("\n".join(report_lines) + "\n", encoding="utf-8")
        print(f"\n✅ HOÀN TẤT CHẨN ĐOÁN! File báo cáo lưu tại:\n   {report_path}")
        return 0
    finally:
        dev.close()


if __name__ == "__main__":
    raise SystemExit(main())
