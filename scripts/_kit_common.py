"""Shared cross-platform helpers (macOS & Windows) for ZVE10-Pico-Recovery-Kit."""
from __future__ import annotations

import glob
import os
import struct
import sys
from pathlib import Path

SCRIPTS_DIR = Path(__file__).resolve().parent
KIT_ROOT = SCRIPTS_DIR.parent
FASTBOOT_ROOT = KIT_ROOT / "toolkit_fastboot"
HOST_DIR = FASTBOOT_ROOT / "host"
PICO_DIR = FASTBOOT_ROOT / "pico"
PREBUILT_DIR = FASTBOOT_ROOT / "prebuilt"
STAGE1_BIN = PREBUILT_DIR / "stage1.bin"
STAGE2_BIN = PREBUILT_DIR / "stage2-flash.bin"
FIRMWARE_UF2 = KIT_ROOT / "firmware" / "zve10_pico_od_reset.uf2"
DEFAULT_BACKUP_DIR = KIT_ROOT / "backups"

SUPPORTED_USER_PARTITIONS = {f"nflasha{i}" for i in (1, 2, 3, 4, 5, 6, 7, 10, 11, 12, 13, 15, 16, 17, 18, 23)}
SPARSE_MAGIC = 0xED26FF3A
SPARSE_BLK = 4096
CHUNK_RAW = 0xCAC1
CHUNK_SKIP = 0xCAC3
BLOCKS_PER_SPLIT = 128  # 512 KiB (< 1 MiB Stage 2 buffer)


def install_libusb_shim() -> None:
    """Ensure PyUSB finds bundled libusb-1.0 on macOS/Windows cleanly without system install."""
    try:
        import libusb_package
        import usb.backend.libusb1 as libusb1
        import usb.core

        be = libusb_package.get_libusb1_backend()
        if be is None:
            lib_path = libusb_package.get_library_path()
            if lib_path:
                be = libusb1.get_backend(find_library=lambda _: str(lib_path))
        if be is not None:
            orig_find = usb.core.find

            def _patched_find(*args, **kwargs):
                if kwargs.get("backend") is None:
                    kwargs["backend"] = be
                return orig_find(*args, **kwargs)

            usb.core.find = _patched_find
    except ImportError:
        pass


def find_pico_port(explicit: str | None = None) -> str:
    """Auto-detect RP2040 Pico USB CDC serial port on macOS, Linux, or Windows."""
    if explicit:
        return explicit

    try:
        from serial.tools import list_ports  # type: ignore

        ports = list(list_ports.comports())
        # Prefer Raspberry Pi RP2040 VID 0x2E8A first
        pico_matches = [p.device for p in ports if p.vid == 0x2E8A]
        if pico_matches:
            return sorted(pico_matches)[0]
        # Next prefer macOS usbmodem / Linux ttyACM / Windows USB Serial
        for p in sorted(ports, key=lambda x: x.device):
            dev = p.device
            desc = (p.description or "").lower()
            if "usbmodem" in dev or "ttyacm" in dev.lower() or "pico" in desc or "usb serial" in desc:
                return dev
    except Exception:
        pass

    if sys.platform == "darwin":
        matches = sorted(glob.glob("/dev/cu.usbmodem*"))
        if matches:
            return matches[0]
    elif os.name != "nt":
        matches = sorted(glob.glob("/dev/ttyACM*"))
        if matches:
            return matches[0]

    hint = (
        "Hãy cắm cáp USB từ máy tính vào Pico (KHÔNG giữ nút BOOTSEL) và nạp .uf2 trước.\n"
        "Trên Windows: kiểm tra cổng COMx trong Device Manager -> Ports (COM & LPT) rồi truyền --port COMx."
        if os.name == "nt"
        else "Hãy cắm cáp USB từ Mac vào Pico (KHÔNG giữ nút BOOTSEL) và kiểm tra /dev/cu.usbmodem*."
    )
    raise SystemExit(f"❌ Không tìm thấy cổng nối tiếp của Raspberry Pi Pico!\n   {hint}")


def build_split_sparse_packets(raw_data: bytes, blocks_per_split: int = BLOCKS_PER_SPLIT) -> list[bytes]:
    """Split a raw partition image into <= 512 KiB sparse packets compatible with stage2-flash."""
    if len(raw_data) % SPARSE_BLK != 0:
        raise ValueError(f"Kích thước ảnh ({len(raw_data)}) không chia hết cho {SPARSE_BLK}")
    total_blks = len(raw_data) // SPARSE_BLK
    packets: list[bytes] = []
    for start_blk in range(0, total_blks, blocks_per_split):
        count_blk = min(blocks_per_split, total_blks - start_blk)
        chunk_bytes = raw_data[start_blk * SPARSE_BLK : (start_blk + count_blk) * SPARSE_BLK]
        chunks = bytearray()
        num_chunks = 0
        if start_blk > 0:
            chunks += struct.pack("<HHII", CHUNK_SKIP, 0, start_blk, 12)
            num_chunks += 1
        chunks += struct.pack("<HHII", CHUNK_RAW, 0, count_blk, 12 + len(chunk_bytes))
        chunks += chunk_bytes
        num_chunks += 1
        hdr = struct.pack(
            "<IHHHHIIII",
            SPARSE_MAGIC,
            1,
            0,
            28,
            12,
            SPARSE_BLK,
            total_blks,
            num_chunks,
            0,
        )
        pkt = hdr + bytes(chunks)
        if len(pkt) > 0x100000:
            raise ValueError(f"Gói sparse vượt ngưỡng 1 MiB: {len(pkt)} B")
        packets.append(pkt)
    return packets


def open_stage2_fastboot(bs_mod, stage2_blob: bytes, expected_stage1: bytes, expected_identity: str, timeout: float = 60.0):
    """Wait for Fastboot 18D1:4EE0, verify & hand off Stage 2 if needed, and run oem emmc-init."""
    dev = bs_mod.Device(bs_mod.wait_for_device(timeout))
    try:
        ver_bl_b, _ = dev.require("getvar:version-bootloader")
        ver_bl = ver_bl_b.decode("ascii", "replace").strip()
        if ver_bl == "":
            bs_mod.handoff(dev, stage2_blob, expected_stage1, expected_identity, allow_writer=True)
        elif ver_bl != expected_identity:
            raise RuntimeError(f"Phiên bản bootloader lạ trên thiết bị: {ver_bl!r}")

        tag, body, _ = dev.command("oem emmc-init")
        if tag != b"OKAY":
            raise RuntimeError(f"oem emmc-init thất bại: {tag!r} {body!r}")
        return dev
    except Exception:
        dev.close()
        raise
