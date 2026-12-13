#!/usr/bin/env python3
"""Hoàn tác nflasha2 về đúng một file backup .bin đã lưu trước đó (nếu cần)."""
from __future__ import annotations

import argparse
import hashlib
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

from _kit_common import HOST_DIR, STAGE2_BIN, build_split_sparse_packets, install_libusb_shim, open_stage2_fastboot  # noqa: E402

NFLASHA2_NAME = "nflasha2"
NFLASHA2_SIZE = 0x01400000


def main() -> int:
    ap = argparse.ArgumentParser(description="Khôi phục nguyên bản nflasha2 từ một file sao lưu .bin 20 MiB")
    ap.add_argument("--image", type=Path, required=True, help="Đường dẫn file nflasha2_before_fix_*.bin")
    ap.add_argument("--no-reboot", action="store_true", help="Không tự reboot sau khi nạp")
    args = ap.parse_args()

    if not args.image.is_file():
        raise SystemExit(f"❌ Không tìm thấy file: {args.image}")
    raw = args.image.read_bytes()
    if len(raw) != NFLASHA2_SIZE:
        raise SystemExit(f"❌ File {args.image.name} có kích thước {len(raw):,} B, không đúng {NFLASHA2_SIZE:,} B!")

    expected_sha = hashlib.sha256(raw).hexdigest()
    packets = build_split_sparse_packets(raw)

    install_libusb_shim()
    if str(HOST_DIR) not in sys.path:
        sys.path.insert(0, str(HOST_DIR))
    import bootstrap as bs  # type: ignore
    import restore_rescue as rr  # type: ignore

    expected_stage1 = bs.verify()
    stage2_blob = STAGE2_BIN.read_bytes()
    expected_identity = bs.verify_stage2(stage2_blob, STAGE2_BIN.with_suffix(".elf"), allow_writer=True)

    print(f"[1/3] Chuẩn bị hoàn tác nflasha2 từ {args.image.name} (SHA256={expected_sha[:16]}...)")
    print("      Đang chờ thiết bị Fastboot USB (18D1:4EE0, tối đa 60 giây)...", flush=True)
    dev = open_stage2_fastboot(bs, stage2_blob, expected_stage1, expected_identity, timeout=60.0)
    try:
        print(f"[2/3] Đang nạp {len(packets)} gói split-sparse...", flush=True)
        for idx, pkt in enumerate(packets, 1):
            bs.download(dev, pkt)
            dev.require(f"flash:{NFLASHA2_NAME}")
            if idx == 1 or idx % 8 == 0 or idx == len(packets):
                print(f"      Tiến độ: {idx}/{len(packets)} ({idx * 100 // len(packets)}%)", flush=True)

        print("[3/3] Đang đọc ngược kiểm chứng SHA-256...", flush=True)
        back = rr.fetch(dev, NFLASHA2_NAME, NFLASHA2_SIZE)
        back_sha = hashlib.sha256(back).hexdigest()
        if back_sha != expected_sha:
            raise RuntimeError(f"SHA-256 đọc ngược ({back_sha}) KHÁC file nguồn ({expected_sha})!")
        print(f"✅ HOÀN TÁC THÀNH CÔNG 100% (SHA-256={back_sha[:16]}...)!")
        if not args.no_reboot:
            dev.require("reboot")
        return 0
    finally:
        dev.close()


if __name__ == "__main__":
    raise SystemExit(main())
