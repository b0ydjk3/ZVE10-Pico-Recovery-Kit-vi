#!/usr/bin/env python3
"""
Nạp an toàn BẤT KỲ phân vùng nào trong 16 phân vùng người dùng của Sony ZV-E10 qua Fastboot.
Bảo vệ:
  - Chặn cứng không cho ghi nflashaB0 / nflashaB1 / nflasha.
  - Bắt buộc dung lượng file .bin khớp chính xác 100% với getvar:partition-size:<tên>.
  - Tự sao lưu phân vùng cũ ra backups/before_write/ trước khi ghi.
  - Chia gói split-sparse <= 512 KiB và đọc ngược kiểm chứng SHA-256 100%.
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

from _kit_common import (  # noqa: E402
    DEFAULT_BACKUP_DIR,
    HOST_DIR,
    STAGE2_BIN,
    SUPPORTED_USER_PARTITIONS,
    build_split_sparse_packets,
    install_libusb_shim,
    open_stage2_fastboot,
)


def main() -> int:
    ap = argparse.ArgumentParser(description="Nạp an toàn 1 phân vùng người dùng qua Fastboot (macOS & Windows)")
    ap.add_argument("--partition", required=True, help="Tên phân vùng (nflasha2, nflasha3, nflasha5, nflasha7, nflasha15...)")
    ap.add_argument("--image", type=Path, required=True, help="Đường dẫn file ảnh .bin cùng firmware và đúng dung lượng")
    ap.add_argument("--reboot", action="store_true", help="Tự khởi động lại máy sau khi kiểm chứng SHA-256 khớp 100%%")
    args = ap.parse_args()

    part = args.partition.strip()
    if part not in SUPPORTED_USER_PARTITIONS:
        raise SystemExit(
            f"❌ Phân vùng {part!r} bị khóa để bảo vệ boot0/boot1! Chỉ hỗ trợ 16 phân vùng:\n"
            f"   {sorted(SUPPORTED_USER_PARTITIONS)}"
        )
    if not args.image.is_file():
        raise SystemExit(f"❌ Không tìm thấy file ảnh: {args.image}")

    new_bytes = args.image.read_bytes()
    new_sha = hashlib.sha256(new_bytes).hexdigest()
    packets = build_split_sparse_packets(new_bytes)

    install_libusb_shim()
    if str(HOST_DIR) not in sys.path:
        sys.path.insert(0, str(HOST_DIR))
    import bootstrap as bs  # type: ignore
    import restore_rescue as rr  # type: ignore

    expected_stage1 = bs.verify()
    stage2_blob = STAGE2_BIN.read_bytes()
    expected_identity = bs.verify_stage2(stage2_blob, STAGE2_BIN.with_suffix(".elf"), allow_writer=True)

    print(f"[1/5] Chuẩn bị nạp {part} từ {args.image.name} ({len(new_bytes):,} B, SHA256={new_sha[:16]}...)")
    print("      Đang chờ máy ảnh ở chế độ Fastboot USB (18D1:4EE0, tối đa 60 giây)...", flush=True)
    dev = open_stage2_fastboot(bs, stage2_blob, expected_stage1, expected_identity, timeout=60.0)
    try:
        sz_body, _ = dev.require(f"getvar:partition-size:{part}")
        dev_size = int(sz_body, 16)
        if dev_size != len(new_bytes):
            raise RuntimeError(
                f"KÍCH THƯỚC KHÔNG KHỚP! Trên máy ảnh {part}={dev_size:,} B, còn file={len(new_bytes):,} B. Đã dừng!"
            )

        print(f"[2/5] Đang sao lưu bản {part} cũ trên máy trước khi ghi đè...", flush=True)
        old_bytes = rr.fetch(dev, part, dev_size)
        pre_dir = DEFAULT_BACKUP_DIR / "before_write"
        pre_dir.mkdir(parents=True, exist_ok=True)
        bak_path = pre_dir / f"{part}_before_write_{time.strftime('%Y%m%d_%H%M%S')}.bin"
        bak_path.write_bytes(old_bytes)
        print(f"      Đã cất bản cũ tại: {bak_path}")

        print(f"[3/5] Đang nạp {len(packets)} gói split-sparse vào {part}...", flush=True)
        for idx, pkt in enumerate(packets, 1):
            bs.download(dev, pkt)
            dev.require(f"flash:{part}")
            if idx == 1 or idx % 20 == 0 or idx == len(packets):
                print(f"      Tiến độ: {idx}/{len(packets)} ({idx * 100 // len(packets)}%)", flush=True)

        print(f"[4/5] Đang đọc ngược {part} để kiểm chứng SHA-256...", flush=True)
        back = rr.fetch(dev, part, dev_size)
        back_sha = hashlib.sha256(back).hexdigest()
        if back_sha != new_sha:
            raise RuntimeError(f"CẢNH BÁO: SHA-256 đọc ngược ({back_sha}) KHÁC file gốc ({new_sha})! Không tự reboot.")

        print(f"[5/5] ✅ GHI & KIỂM CHỨNG {part} KHỚP 100% (SHA256={back_sha[:16]}...)!")
        if args.reboot:
            dev.require("reboot")
            print("🎉 Đã gửi lệnh khởi động lại máy ảnh!")
        return 0
    finally:
        dev.close()


if __name__ == "__main__":
    raise SystemExit(main())
