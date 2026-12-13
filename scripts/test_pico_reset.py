#!/usr/bin/env python3
"""
Kiểm tra nhanh Raspberry Pi Pico và bắn thử 1 xung Reset 10us (0% ghi RAM / eMMC).
Hỗ trợ cả macOS và Windows.
"""
from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

from _kit_common import PICO_DIR, find_pico_port  # noqa: E402

EXPECTED_VERSION = b"zve10_uart_od 15"


def main() -> int:
    ap = argparse.ArgumentParser(description="Kiểm tra Pico RP2040 và thử xung Reset an toàn")
    ap.add_argument("--port", default=None, help="Cổng Pico (/dev/cu.usbmodem* trên Mac hoặc COMx trên Windows)")
    ap.add_argument("--inspect-only", action="store_true", help="Chỉ kiểm tra firmware Pico, chưa bắn xung Reset")
    args = ap.parse_args()

    port = find_pico_port(args.port)
    sys.path.insert(0, str(PICO_DIR))
    from pico_link import Link  # type: ignore

    link = Link(port)
    try:
        ver = link.exchange(1)
        if ver != EXPECTED_VERSION:
            raise SystemExit(f"❌ Sai firmware trên Pico: nhận được {ver!r}, cần {EXPECTED_VERSION!r}")
        st = link.status()
        print(f"[1/2] ✅ Pico tại {port}: {ver.decode()} | status={st}")
        if (
            st["mode"] != 0
            or st["gpio_function"] != 5
            or st["pull_up"]
            or st["pull_down"]
            or st["push_pull_build"]
            or st["blob_pending"]
        ):
            raise SystemExit("❌ Pico không ở trạng thái Open-Drain hợp lệ!")

        if args.inspect_only:
            return 0

        print("\n[2/2] Bắn DUY NHẤT 1 xung Reset 10us qua GP27 -> 470Ω -> D+ (0 ghi bộ nhớ)...")
        link.exchange(2)
        time.sleep(0.15)
        after = link.status()
        print(f"      Trạng thái GP28 (D-) sau Reset: {after}")
        if after["level"] == 1:
            print("      ✅ Chân D- (GP28) đọc thấy mức HIGH (level=1): Máy ảnh ĐÃ KẾT NỐI ĐIỆN tốt!")
        else:
            print(
                "      ⚠️ Chân D- vẫn đọc level=0! Kiểm tra lại:\n"
                "         1) Đổi dây GND trên mạch USB-C 24P qua lại giữa 4 chân GND (A1, A12, B1, B12) — TRÁNH SGND!\n"
                "         2) Kiểm tra đầu 24P cắm chặt vào ZV-E10, pin đầy, công tắc máy ảnh ON\n"
                "         3) Kiểm tra trở 5.1kΩ (A5+B5 -> GND) và trở 470Ω (GP27 -> D+)"
            )
    finally:
        try:
            link.exchange(3, b"\x00")
        except Exception:
            pass
        link.serial.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
