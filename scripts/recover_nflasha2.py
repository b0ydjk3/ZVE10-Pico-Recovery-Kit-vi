#!/usr/bin/env python3
"""
Khôi phục an toàn phân vùng cấu hình khởi động nflasha2 (/setting) cho Sony ZV-E10 (Gen 1)
trên cả macOS và Windows qua giao thức Fastboot RAM (stage1 -> stage2-flash).

Điểm nổi bật:
  - Đọc/sửa ảnh FAT12 hoàn toàn bằng Python thuần (fat_image.py), KHÔNG cần hdiutil/mount.
  - Đọc 2 lần kiểm chứng SHA-256 trước khi sao lưu bản gốc vào backups/.
  - Đặt mode/dmode = "3\\n", xóa trống mode/preload, và trả warm.mode=2 trong kemco.txt
    (tự giữ nguyên toàn bộ tham số gốc của đúng chiếc máy đó, hoặc dùng --kemco-orig nếu có).
  - Chia gói split-sparse <= 512 KiB, nạp xong đọc ngược toàn bộ 20 MiB đối chiếu SHA-256 100%.
"""
from __future__ import annotations

import argparse
import hashlib
import re
import shutil
import struct
import sys
import tempfile
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

from _kit_common import (  # noqa: E402
    DEFAULT_BACKUP_DIR,
    HOST_DIR,
    STAGE2_BIN,
    build_split_sparse_packets,
    install_libusb_shim,
    open_stage2_fastboot,
)
from fat_image import FatImage  # noqa: E402

NFLASHA2_NAME = "nflasha2"
NFLASHA2_SIZE = 0x01400000  # 20,971,520 bytes


def _restore_kemco_warm_mode2(current_kemco: bytes | None, kemco_orig_path: Path | None) -> bytes:
    """Restore kemco.txt to warm.mode=2: prefer explicit --kemco-orig, else patch camera's own kemco.txt."""
    if kemco_orig_path is not None:
        if not kemco_orig_path.is_file():
            raise FileNotFoundError(f"Không thấy file kemco.txt gốc tại: {kemco_orig_path}")
        orig = kemco_orig_path.read_bytes()
        if b"warm.mode=2" not in orig:
            raise ValueError(f"File {kemco_orig_path} không chứa 'warm.mode=2'!")
        return orig

    # Default for any FW (2.02 or 2.03): patch warm.mode in the camera's own intact kemco.txt
    if current_kemco is not None:
        try:
            text = current_kemco.decode("ascii", errors="strict")
            if re.search(r"(?m)^warm\.mode=\d+", text):
                updated = re.sub(r"(?m)^warm\.mode=\d+", "warm.mode=2", text)
                return updated.encode("ascii")
        except UnicodeDecodeError:
            pass

    raise ValueError(
        "Không thể khôi phục kemco.txt vì file trên máy bị thiếu/hỏng và chưa truyền --kemco-orig <duong_dan_file>!"
    )


def patch_nflasha2_image(orig_img_path: Path, out_img_path: Path, kemco_orig_path: Path | None = None) -> None:
    """Sửa đúng 3 file cấu hình khởi động trên bản sao FAT12 của nflasha2 và kiểm chứng lại."""
    shutil.copyfile(orig_img_path, out_img_path)
    fat = FatImage.from_bytes(out_img_path.read_bytes())

    old_dmode = fat.read_file("mode/dmode") if fat.exists("mode/dmode") else b"<NONE>"
    old_preload = fat.read_file("mode/preload") if fat.exists("mode/preload") else b"<NONE>"
    current_kemco = fat.read_file("kemco.txt") if fat.exists("kemco.txt") else None
    print(f"      Trạng thái cũ trên máy: dmode={old_dmode!r}, preload={old_preload!r}")

    new_kemco = _restore_kemco_warm_mode2(current_kemco, kemco_orig_path)

    fat.write_file("mode/dmode", b"3\n")
    fat.write_file("mode/preload", b"")
    fat.write_file("kemco.txt", new_kemco)

    patched_bytes = fat.to_bytes()
    if len(patched_bytes) != NFLASHA2_SIZE:
        raise RuntimeError(f"Kích thước ảnh sau sửa bị lệch: {len(patched_bytes)} != {NFLASHA2_SIZE}")
    out_img_path.write_bytes(patched_bytes)

    # Đọc kiểm chứng lại từ file vừa ghi trên đĩa
    verify_fat = FatImage.from_bytes(out_img_path.read_bytes())
    v_dmode = verify_fat.read_file("mode/dmode")
    v_preload = verify_fat.read_file("mode/preload")
    v_kemco = verify_fat.read_file("kemco.txt")
    if v_dmode != b"3\n":
        raise RuntimeError(f"Kiểm tra lại dmode thất bại: {v_dmode!r}")
    if v_preload != b"":
        raise RuntimeError(f"Kiểm tra lại preload thất bại: {v_preload!r}")
    if b"warm.mode=2" not in v_kemco:
        raise RuntimeError("Kiểm tra lại kemco.txt không có warm.mode=2!")


def fastboot_download_and_flash(bs_mod, dev, part_name: str, packets: list[bytes]) -> None:
    for idx, pkt in enumerate(packets, 1):
        bs_mod.download(dev, pkt)
        dev.require(f"flash:{part_name}")
        if idx == 1 or idx % 8 == 0 or idx == len(packets):
            print(f"      Đã nạp an toàn {idx}/{len(packets)} phần ({idx * 100 // len(packets)}%)", flush=True)


def run_hardware_recovery(kemco_orig_path: Path | None = None, no_reboot: bool = False, backup_dir: Path = DEFAULT_BACKUP_DIR) -> int:
    install_libusb_shim()
    if str(HOST_DIR) not in sys.path:
        sys.path.insert(0, str(HOST_DIR))
    import bootstrap as bs  # type: ignore
    import restore_rescue as rr  # type: ignore

    if not STAGE2_BIN.is_file():
        raise FileNotFoundError(f"Thiếu file stage2-flash.bin tại: {STAGE2_BIN}")

    expected_stage1 = bs.verify()
    stage2_blob = STAGE2_BIN.read_bytes()
    expected_identity = bs.verify_stage2(stage2_blob, STAGE2_BIN.with_suffix(".elf"), allow_writer=True)

    print("[1/6] Đang chờ máy ảnh ZV-E10 ở chế độ Fastboot USB (18D1:4EE0, tối đa 60 giây)...", flush=True)
    dev = open_stage2_fastboot(bs, stage2_blob, expected_stage1, expected_identity, timeout=60.0)
    try:
        sn_body, _ = dev.require("getvar:serialno")
        print(f"      Đã kết nối Stage 2 thành công! (serialno={sn_body.decode('ascii', 'replace').strip()!r})")

        print("[2/6] Kiểm tra kích thước phân vùng nflasha2...")
        sz_body, _ = dev.require(f"getvar:partition-size:{NFLASHA2_NAME}")
        dev_size = int(sz_body, 16)
        if dev_size != NFLASHA2_SIZE:
            raise RuntimeError(f"Kích thước nflasha2 trên máy ({dev_size:#x}) khác chuẩn {NFLASHA2_SIZE:#x}!")

        print("[3/6] Đang sao lưu phân vùng nflasha2 hiện tại (2 lần đọc đối chiếu SHA-256)...", flush=True)
        read1 = rr.fetch(dev, NFLASHA2_NAME, NFLASHA2_SIZE)
        read2 = rr.fetch(dev, NFLASHA2_NAME, NFLASHA2_SIZE)
        sha1 = hashlib.sha256(read1).hexdigest()
        sha2 = hashlib.sha256(read2).hexdigest()
        if sha1 != sha2:
            raise RuntimeError("Hai lần đọc sao lưu không khớp SHA-256 — hãy kiểm tra cáp USB rồi chạy lại!")

        backup_dir.mkdir(parents=True, exist_ok=True)
        stamp = time.strftime("%Y%m%d_%H%M%S")
        orig_bak_path = backup_dir / f"nflasha2_before_fix_{stamp}.bin"
        orig_bak_path.write_bytes(read1)
        print(f"      Đã lưu bản sao lưu gốc tại: {orig_bak_path} (SHA-256: {sha1[:16]}...)")

        print("[4/6] Đang sửa dmode=3, xóa preload và trả lại warm.mode=2 trong kemco.txt...", flush=True)
        restored_path = backup_dir / f"nflasha2_restored_{stamp}.bin"
        patch_nflasha2_image(orig_bak_path, restored_path, kemco_orig_path)
        restored_bytes = restored_path.read_bytes()
        expected_sha = hashlib.sha256(restored_bytes).hexdigest()

        print("[5/6] Đang chuẩn bị gói nạp split-sparse (40 phần)...", flush=True)
        packets = build_split_sparse_packets(restored_bytes)

        print(f"[6/6] Đang nạp nflasha2 đã sửa ({len(packets)} phần) và đọc ngược kiểm chứng SHA-256...", flush=True)
        fastboot_download_and_flash(bs, dev, NFLASHA2_NAME, packets)

        readback = rr.fetch(dev, NFLASHA2_NAME, NFLASHA2_SIZE)
        readback_sha = hashlib.sha256(readback).hexdigest()
        if readback_sha != expected_sha:
            raise RuntimeError(
                f"CẢNH BÁO: SHA-256 đọc ngược ({readback_sha}) KHÁC ảnh đã sửa ({expected_sha})! Không tự reboot."
            )
        print(f"      ✅ KIỂM CHỨNG ĐỌC NGƯỢC KHỚP 100% (SHA-256: {readback_sha[:16]}...)!")

        if not no_reboot:
            print("      Đang gửi lệnh khởi động lại máy ảnh (reboot)...", flush=True)
            dev.require("reboot")
            print("\n🎉 HOÀN TẤT! Nếu màn hình chưa tự lên ngay, hãy rút cáp và tháo/lắp pin 5 giây rồi bật ON!")
        else:
            print("\n✅ Đã nạp xong (--no-reboot).")
        return 0
    finally:
        dev.close()


def _create_synthetic_fat12(size: int = NFLASHA2_SIZE) -> bytes:
    """Create a valid minimal FAT12 image matching ZV-E10 nflasha2 geometry for self-test."""
    bps, spc, rsvd, nfats, root_ent, fat_sz = 512, 32, 1, 1, 512, 4
    buf = bytearray(size)
    buf[0:3] = b"\xEB\x3C\x90"
    buf[3:11] = b"mkdosfs\x00"
    struct.pack_into("<HBHBHHBHHHII", buf, 11, bps, spc, rsvd, nfats, root_ent, size // bps, 0xF8, fat_sz, 32, 64, 0, 0)
    buf[54:62] = b"FAT12   "
    buf[510:512] = b"\x55\xAA"
    fat_off = rsvd * bps
    buf[fat_off : fat_off + 3] = b"\xF8\xFF\xFF"

    # Allocate cluster 2 for directory `mode`
    data_off = (rsvd + nfats * fat_sz) * bps + root_ent * 32
    fat = FatImage(buf)
    fat._set_fat(2, 0xFFF)

    root_off = (rsvd + nfats * fat_sz) * bps
    # Root entry 0: `MODE` dir at cluster 2
    mode_ent = bytearray(32)
    mode_ent[:11] = b"MODE       "
    mode_ent[11] = 0x10
    struct.pack_into("<HI", mode_ent, 26, 2, 0)
    buf[root_off : root_off + 32] = mode_ent

    # Inside `mode` directory (cluster 2): `.` and `..`
    m_off = data_off
    for idx, nm, cl in ((0, b".          ", 2), (1, b"..         ", 0)):
        e = bytearray(32)
        e[:11] = nm
        e[11] = 0x10
        struct.pack_into("<HI", e, 26, cl, 0)
        buf[m_off + idx * 32 : m_off + (idx + 1) * 32] = e

    fat = FatImage(buf)
    fat.write_file("mode/dmode", b"3p\n")
    fat.write_file("mode/preload", b"/usr/tool/libmcheckb.so:/log/libzve10plugin.so\n")
    fat.write_file("kemco.txt", b"kemco\r\nwarm.mode=0\r\nwarm.tmo=100000\r\n")
    return fat.to_bytes()


def run_self_test() -> int:
    print("[SELF-TEST] Giả lập kiểm tra luồng khôi phục nflasha2 (FatImage + Split-Sparse + SHA-256)...")
    with tempfile.TemporaryDirectory(prefix="zve10_kit_selftest_") as td:
        tmp = Path(td)
        orig_p = tmp / "orig.bin"
        out_p = tmp / "restored.bin"
        orig_p.write_bytes(_create_synthetic_fat12())
        patch_nflasha2_image(orig_p, out_p)

        restored = out_p.read_bytes()
        v = FatImage.from_bytes(restored)
        assert v.read_file("mode/dmode") == b"3\n"
        assert v.read_file("mode/preload") == b""
        assert v.read_file("kemco.txt") == b"kemco\r\nwarm.mode=2\r\nwarm.tmo=100000\r\n"

        pkts = build_split_sparse_packets(restored)
        assert len(pkts) == 40
        print("[SELF-TEST] ✅ Đạt 100%: sửa chuẩn 3 file FAT12 và chia đúng 40 gói sparse!")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description="Khôi phục an toàn phân vùng nflasha2 (/setting) Sony ZV-E10")
    ap.add_argument("--kemco-orig", type=Path, default=None, help="(Tùy chọn) Đường dẫn file kemco.txt gốc nếu có")
    ap.add_argument("--backup-dir", type=Path, default=DEFAULT_BACKUP_DIR, help="Thư mục lưu bản sao lưu")
    ap.add_argument("--no-reboot", action="store_true", help="Không tự reboot sau khi ghi")
    ap.add_argument("--self-test", action="store_true", help="Chạy kiểm tra ngoại tuyến không cần máy ảnh")
    args = ap.parse_args()

    if args.self_test:
        return run_self_test()
    return run_hardware_recovery(kemco_orig_path=args.kemco_orig, no_reboot=args.no_reboot, backup_dir=args.backup_dir)


if __name__ == "__main__":
    raise SystemExit(main())
