#!/usr/bin/env python3
"""
Sao lưu CHỈ ĐỌC 100% các phân vùng Sony ZV-E10 qua Fastboot (stage2-flash).
Xuất các file .bin, SHA256SUMS và partition-layout.json ra thư mục backups/.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

from _kit_common import DEFAULT_BACKUP_DIR, HOST_DIR, STAGE2_BIN, install_libusb_shim, open_stage2_fastboot  # noqa: E402


def parse_oem_partition_lines(infos: list[str]) -> list[dict[str, int | str]]:
    rows: list[dict[str, int | str]] = []
    for ln in infos:
        m = re.match(r"^\s*(\S+)\s+start=([0-9a-fA-F]+)\s+size=([0-9a-fA-F]+)\s+dev=([0-9a-fA-F]+)", ln)
        if m:
            rows.append(
                {
                    "name": m.group(1),
                    "start": int(m.group(2), 16),
                    "bytes": int(m.group(3), 16),
                    "dev": int(m.group(4), 16),
                }
            )
    return rows


def main() -> int:
    ap = argparse.ArgumentParser(description="Sao lưu chỉ đọc phân vùng Sony ZV-E10 qua Fastboot")
    ap.add_argument(
        "--mode",
        choices=["critical", "all-16", "custom"],
        default="critical",
        help="critical=nflasha2,3,5,7,10,11; all-16=toàn bộ phân vùng + B0/B1; custom=theo --partitions",
    )
    ap.add_argument("--partitions", default="", help="Danh sách phân vùng cách nhau bằng dấu phẩy khi dùng --mode custom")
    ap.add_argument("--out-dir", type=Path, default=None, help="Thư mục lưu backup")
    args = ap.parse_args()

    install_libusb_shim()
    if str(HOST_DIR) not in sys.path:
        sys.path.insert(0, str(HOST_DIR))
    import bootstrap as bs  # type: ignore
    import restore_rescue as rr  # type: ignore

    expected_stage1 = bs.verify()
    stage2_blob = STAGE2_BIN.read_bytes()
    expected_identity = bs.verify_stage2(stage2_blob, STAGE2_BIN.with_suffix(".elf"), allow_writer=True)

    out_dir = args.out_dir or (DEFAULT_BACKUP_DIR / time.strftime("fb_%Y%m%d_%H%M%S"))
    out_dir.mkdir(parents=True, exist_ok=True)

    print("[1/3] Đang chờ máy ảnh ở chế độ Fastboot USB (18D1:4EE0, tối đa 60 giây)...", flush=True)
    dev = open_stage2_fastboot(bs, stage2_blob, expected_stage1, expected_identity, timeout=60.0)
    try:
        _, pt_infos = dev.require("oem partition")
        table = parse_oem_partition_lines(pt_infos)
        by_name = {str(r["name"]): r for r in table}

        if args.mode == "critical":
            targets = ["nflasha2", "nflasha7", "nflasha10", "nflasha3", "nflasha5", "nflasha11"]
        elif args.mode == "all-16":
            targets = [str(r["name"]) for r in table if r["name"] != "nflasha"]
        else:
            targets = [p.strip() for p in args.partitions.split(",") if p.strip()]
            if not targets:
                raise SystemExit("❌ Cần truyền --partitions khi chọn --mode custom")

        print(f"[2/3] Bảng phân vùng có {len(table)} mục. Bắt đầu sao lưu {len(targets)} phân vùng...", flush=True)
        sums: list[str] = []
        manifest_rows = []
        for idx, name in enumerate(targets, 1):
            row = by_name.get(name)
            if not row:
                print(f"  [!] Bỏ qua {name}: không thấy trong bảng phân vùng của máy")
                continue
            size = int(row["bytes"])
            print(f"  ({idx}/{len(targets)}) Đang đọc {name} ({size / (1024*1024):.2f} MB)...", flush=True)
            data = rr.fetch(dev, name, size)
            sha = hashlib.sha256(data).hexdigest()
            (out_dir / f"{name}.bin").write_bytes(data)
            sums.append(f"{sha}  {name}.bin")
            manifest_rows.append(
                {
                    "name": name,
                    "offset": int(row["start"]),
                    "bytes": size,
                    "dev": int(row["dev"]),
                    "sha256": sha,
                }
            )

        (out_dir / "SHA256SUMS").write_text("\n".join(sums) + "\n", encoding="utf-8")
        (out_dir / "partition-layout.json").write_text(
            json.dumps({"partitions": manifest_rows}, indent=2) + "\n", encoding="utf-8"
        )
        print(f"\n[3/3] ✅ SAO LƯU HOÀN TẤT! Đã lưu tại:\n   {out_dir}")
        return 0
    finally:
        dev.close()


if __name__ == "__main__":
    raise SystemExit(main())
