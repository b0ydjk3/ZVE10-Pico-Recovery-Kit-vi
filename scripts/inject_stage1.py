#!/usr/bin/env python3
"""
Kích hoạt BootROM Fastboot (18D1:4EE0) cho Sony ZV-E10 qua Raspberry Pi Pico (Stage 1).
Hỗ trợ cả macOS và Windows.
"""
from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

from _kit_common import PICO_DIR, STAGE1_BIN, find_pico_port  # noqa: E402


def main() -> int:
    ap = argparse.ArgumentParser(description="Bơm Stage 1 mở khóa Fastboot qua Pico RP2040")
    ap.add_argument("--port", default=None, help="Cổng Pico (/dev/cu.usbmodem* hoặc COMx; bỏ trống = tự tìm)")
    ap.add_argument("--duration", type=int, default=15, help="Thời gian phát tín hiệu nạp (giây, mặc định 15)")
    ap.add_argument("--no-reset", action="store_true", help="Chế độ Cold-Boot (không bắn xung Reset GP27; dùng kèm tháo/lắp pin)")
    args = ap.parse_args()

    if not STAGE1_BIN.is_file():
        raise SystemExit(f"❌ Không tìm thấy file Stage 1 tại: {STAGE1_BIN}")

    port = find_pico_port(args.port)
    print(f"[1/2] ✅ Đã nhận Raspberry Pi Pico tại cổng: {port}")
    print(f"[2/2] Đang bắn xung đánh thức và nạp stage1.bin ({args.duration} giây)...")
    print("      Mắt nhìn ĐÈN ĐỎ DƯỚI ĐÁY MÁY ẢNH ngay từ bây giờ!\n")

    sys.path.insert(0, str(PICO_DIR))
    import inject_payload  # type: ignore

    payload = STAGE1_BIN.read_bytes()
    if not payload or len(payload) > 8192:
        raise SystemExit(f"❌ Kích thước stage1.bin không hợp lệ: {len(payload)} bytes")

    # Fast reliable 2ms inter-record cadence (matches validated ZV-E10 BootROM UART timing)
    inject_payload.run(
        port=port,
        payload=payload,
        payload_name=str(STAGE1_BIN),
        duration=args.duration,
        record_gap=0.002,
        reset=not args.no_reset,
    )

    usb_note = (
        "     (Trên Windows: nhớ đã cài driver libusbK/WinUSB bằng Zadig cho thiết bị 18D1:4EE0!)\n"
        if os.name == "nt"
        else ""
    )
    print(
        "\n👉 QUAN SÁT ĐÈN ĐỎ ĐÁY MÁY ẢNH NGAY LÚC NÀY (Pico phát 1 chiều nên máy tính không tự báo đèn):\n"
        "   - Thấy đèn đỏ sáng 1 nhịp dài (~0.4s) rồi CHỚP ĐỀU MỖI 2 GIÂY 1 CÁI:\n"
        "     ✅ THÀNH CÔNG! Rút ngay đầu USB-C 24P khỏi máy ảnh -> cắm CÁP USB-C THƯỜNG\n"
        "     từ máy ảnh vào máy tính trong vòng 25 giây -> chạy ngay lệnh Bước tiếp theo!\n"
        f"{usb_note}"
        "   - Nếu đèn chỉ chớp 1 phát rồi tắt im lìm:\n"
        "     🔁 Rút đầu 24P ra, lật ngược 180° cắm lại (hoặc chạy test_pico_reset.py kiểm tra GND)\n"
        "     rồi chạy lại lệnh inject_stage1.py này."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
