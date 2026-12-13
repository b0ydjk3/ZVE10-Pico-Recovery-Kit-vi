"""Pure-Python cross-platform FAT12/FAT16 reader & safe file updater (no OS mount required)."""
from __future__ import annotations

import struct
from dataclasses import dataclass


@dataclass
class FatEntry:
    name: str
    short_name: bytes
    attr: int
    first_cluster: int
    size: int
    dir_entries_locs: list[tuple[int, int]]  # (cluster_or_0_for_root, byte_offset_within_region)


class FatImage:
    """Minimal, specification-compliant FAT12/FAT16 handler for Sony ZV-E10 partitions."""

    def __init__(self, data: bytearray):
        self.buf = data
        self.bps, self.spc, self.rsvd, self.nfats, self.root_ent, tot16, _media, self.fat_sz, _spt, _heads, _hid, tot32 = (
            struct.unpack_from("<HBHBHHBHHHII", self.buf, 11)
        )
        self.tot_sectors = tot16 if tot16 != 0 else tot32
        self.fat_start = self.rsvd * self.bps
        self.fat_bytes = self.fat_sz * self.bps
        self.root_start = (self.rsvd + self.nfats * self.fat_sz) * self.bps
        self.root_bytes = self.root_ent * 32
        self.data_start = self.root_start + self.root_bytes
        self.cluster_size = self.bps * self.spc
        data_sectors = self.tot_sectors - (self.rsvd + self.nfats * self.fat_sz + self.root_bytes // self.bps)
        self.total_clusters = data_sectors // self.spc
        if self.total_clusters < 4085:
            self.fat_bits = 12
            self.eoc_min = 0xFF8
            self.eoc_val = 0xFFF
        elif self.total_clusters < 65525:
            self.fat_bits = 16
            self.eoc_min = 0xFFF8
            self.eoc_val = 0xFFFF
        else:
            raise ValueError(f"Unsupported FAT32 volume ({self.total_clusters} clusters)")

    @classmethod
    def from_bytes(cls, raw: bytes) -> "FatImage":
        return cls(bytearray(raw))

    def to_bytes(self) -> bytes:
        return bytes(self.buf)

    def _get_fat(self, cluster: int) -> int:
        if self.fat_bits == 12:
            off = self.fat_start + (cluster * 3) // 2
            pair = struct.unpack_from("<H", self.buf, off)[0]
            return (pair >> 4) if (cluster & 1) else (pair & 0x0FFF)
        off = self.fat_start + cluster * 2
        return struct.unpack_from("<H", self.buf, off)[0]

    def _set_fat(self, cluster: int, val: int) -> None:
        for f in range(self.nfats):
            fstart = self.fat_start + f * self.fat_bytes
            if self.fat_bits == 12:
                off = fstart + (cluster * 3) // 2
                pair = struct.unpack_from("<H", self.buf, off)[0]
                if cluster & 1:
                    pair = (pair & 0x000F) | ((val & 0x0FFF) << 4)
                else:
                    pair = (pair & 0xF000) | (val & 0x0FFF)
                struct.pack_into("<H", self.buf, off, pair)
            else:
                off = fstart + cluster * 2
                struct.pack_into("<H", self.buf, off, val & 0xFFFF)

    def _cluster_offset(self, cluster: int) -> int:
        if cluster < 2 or cluster >= 2 + self.total_clusters:
            raise ValueError(f"Invalid cluster {cluster}")
        return self.data_start + (cluster - 2) * self.cluster_size

    def _walk_chain(self, first_cluster: int) -> list[int]:
        if first_cluster < 2:
            return []
        chain = []
        seen = set()
        cur = first_cluster
        while 2 <= cur < self.eoc_min:
            if cur in seen:
                raise ValueError(f"FAT cluster loop at {cur}")
            seen.add(cur)
            chain.append(cur)
            cur = self._get_fat(cur)
        return chain

    def _alloc_cluster(self) -> int:
        for cl in range(2, 2 + self.total_clusters):
            if self._get_fat(cl) == 0:
                self._set_fat(cl, self.eoc_val)
                off = self._cluster_offset(cl)
                self.buf[off : off + self.cluster_size] = b"\x00" * self.cluster_size
                return cl
        raise RuntimeError("Hết dung lượng trống trên ảnh FAT!")

    @staticmethod
    def _decode_lfn_part(raw32: bytes) -> str:
        chars = raw32[1:11] + raw32[14:26] + raw32[28:32]
        text = chars.decode("utf-16-le", errors="replace")
        if "\x00" in text:
            text = text.split("\x00", 1)[0]
        return text

    @staticmethod
    def _decode_short_name(raw11: bytes) -> str:
        base = raw11[:8].decode("ascii", "replace").rstrip(" ")
        ext = raw11[8:11].decode("ascii", "replace").rstrip(" ")
        return f"{base}.{ext}" if ext else base

    def _read_dir_slots(self, dir_cluster: int) -> list[tuple[int, int, bytes]]:
        slots: list[tuple[int, int, bytes]] = []
        if dir_cluster == 0:
            for off in range(0, self.root_bytes, 32):
                slots.append((0, self.root_start + off, bytes(self.buf[self.root_start + off : self.root_start + off + 32])))
        else:
            for cl in self._walk_chain(dir_cluster):
                base = self._cluster_offset(cl)
                for off in range(0, self.cluster_size, 32):
                    slots.append((cl, base + off, bytes(self.buf[base + off : base + off + 32])))
        return slots

    def _list_dir(self, dir_cluster: int) -> list[FatEntry]:
        entries: list[FatEntry] = []
        lfn_parts: list[str] = []
        lfn_locs: list[tuple[int, int]] = []
        for cl, abs_off, raw in self._read_dir_slots(dir_cluster):
            first = raw[0]
            if first == 0x00:
                break
            if first == 0xE5:
                lfn_parts.clear()
                lfn_locs.clear()
                continue
            attr = raw[11]
            if attr == 0x0F:
                lfn_parts.insert(0, self._decode_lfn_part(raw))
                lfn_locs.append((cl, abs_off))
                continue
            if attr & 0x08:  # Volume ID
                lfn_parts.clear()
                lfn_locs.clear()
                continue
            short_raw = raw[:11]
            name = "".join(lfn_parts) if lfn_parts else self._decode_short_name(short_raw)
            if name in (".", ".."):
                lfn_parts.clear()
                lfn_locs.clear()
                continue
            fcl, sz = struct.unpack_from("<HI", raw, 26)
            locs = list(lfn_locs) + [(cl, abs_off)]
            entries.append(FatEntry(name=name, short_name=short_raw, attr=attr, first_cluster=fcl, size=sz, dir_entries_locs=locs))
            lfn_parts.clear()
            lfn_locs.clear()
        return entries

    def _find_entry(self, rel_path: str) -> FatEntry | None:
        parts = [p for p in rel_path.strip("/").split("/") if p]
        cur_dir = 0
        for idx, part in enumerate(parts):
            wanted = part.lower()
            found = None
            for ent in self._list_dir(cur_dir):
                if ent.name.lower() == wanted or self._decode_short_name(ent.short_name).lower() == wanted:
                    found = ent
                    break
            if found is None:
                return None
            if idx == len(parts) - 1:
                return found
            if not (found.attr & 0x10):
                return None
            cur_dir = found.first_cluster
        return None

    def list_files(self) -> list[tuple[str, int]]:
        out: list[tuple[str, int]] = []

        def _walk(dir_cl: int, prefix: str) -> None:
            for ent in sorted(self._list_dir(dir_cl), key=lambda e: e.name.lower()):
                path = f"{prefix}/{ent.name}" if prefix else ent.name
                if ent.attr & 0x10:
                    _walk(ent.first_cluster, path)
                else:
                    out.append((path, ent.size))

        _walk(0, "")
        return out

    def exists(self, rel_path: str) -> bool:
        return self._find_entry(rel_path) is not None

    def read_file(self, rel_path: str) -> bytes:
        ent = self._find_entry(rel_path)
        if ent is None or (ent.attr & 0x10):
            raise FileNotFoundError(f"Không thấy file {rel_path!r} trong ảnh FAT")
        if ent.size == 0 or ent.first_cluster == 0:
            return b""
        data = bytearray()
        for cl in self._walk_chain(ent.first_cluster):
            off = self._cluster_offset(cl)
            data.extend(self.buf[off : off + self.cluster_size])
        return bytes(data[: ent.size])

    def _create_empty_file_entry(self, dir_cluster: int, filename: str) -> FatEntry:
        """Create a simple 8.3 (or short+LFN) empty file entry in an existing directory."""
        if "/" in filename:
            raise ValueError("Parent directory must already exist")
        base, ext = (filename.split(".", 1) + [""])[:2]
        if len(base) > 8 or len(ext) > 3 or not base.isascii() or not ext.isascii():
            raise ValueError(f"Tên file tạo mới quá dài cho 8.3: {filename!r}")
        short11 = (base.upper().ljust(8, " ") + ext.upper().ljust(3, " ")).encode("ascii")
        # Include 1 LFN slot with lowercase exact name to match Sony conventions cleanly
        chksum = 0
        for b in short11:
            chksum = (((chksum & 1) << 7) + (chksum >> 1) + b) & 0xFF

        slots = self._read_dir_slots(dir_cluster)
        # Find 2 consecutive free slots (0x00 or 0xE5)
        target_pair: tuple[tuple[int, int], tuple[int, int]] | None = None
        for i in range(len(slots) - 1):
            if slots[i][2][0] in (0x00, 0xE5) and slots[i + 1][2][0] in (0x00, 0xE5):
                target_pair = ((slots[i][0], slots[i][1]), (slots[i + 1][0], slots[i + 1][1]))
                break
        if target_pair is None:
            raise RuntimeError("Không còn chỗ trống trong thư mục FAT")

        # Build LFN entry for `filename` (up to 13 UCS-2 chars)
        u16 = [ord(c) for c in filename] + [0x0000]
        while len(u16) < 13:
            u16.append(0xFFFF)
        lfn_raw = bytearray(32)
        lfn_raw[0] = 0x41
        for k in range(5):
            struct.pack_into("<H", lfn_raw, 1 + k * 2, u16[k])
        lfn_raw[11] = 0x0F
        lfn_raw[13] = chksum
        for k in range(6):
            struct.pack_into("<H", lfn_raw, 14 + k * 2, u16[5 + k])
        for k in range(2):
            struct.pack_into("<H", lfn_raw, 28 + k * 2, u16[11 + k])

        s_raw = bytearray(32)
        s_raw[:11] = short11
        s_raw[11] = 0x20  # ARCHIVE

        (cl0, off0), (cl1, off1) = target_pair
        self.buf[off0 : off0 + 32] = lfn_raw
        self.buf[off1 : off1 + 32] = s_raw
        return FatEntry(name=filename, short_name=short11, attr=0x20, first_cluster=0, size=0, dir_entries_locs=[(cl0, off0), (cl1, off1)])

    def write_file(self, rel_path: str, payload: bytes) -> None:
        """Write/replace a file cleanly in the FAT12/FAT16 image and update cluster chains."""
        parts = [p for p in rel_path.strip("/").split("/") if p]
        ent = self._find_entry(rel_path)
        if ent is None:
            parent_cl = 0
            if len(parts) > 1:
                parent_ent = self._find_entry("/".join(parts[:-1]))
                if parent_ent is None or not (parent_ent.attr & 0x10):
                    raise FileNotFoundError(f"Thiếu thư mục cha cho {rel_path!r}")
                parent_cl = parent_ent.first_cluster
            ent = self._create_empty_file_entry(parent_cl, parts[-1])
        elif ent.attr & 0x10:
            raise IsADirectoryError(f"{rel_path!r} là thư mục")

        old_chain = self._walk_chain(ent.first_cluster)
        needed = 0 if len(payload) == 0 else (len(payload) + self.cluster_size - 1) // self.cluster_size

        if needed == 0:
            new_chain: list[int] = []
            for cl in old_chain:
                self._set_fat(cl, 0)
        else:
            new_chain = list(old_chain[:needed])
            # Free leftover clusters if file shrank
            for cl in old_chain[needed:]:
                self._set_fat(cl, 0)
            # Allocate additional clusters if file grew
            while len(new_chain) < needed:
                cl = self._alloc_cluster()
                if new_chain:
                    self._set_fat(new_chain[-1], cl)
                new_chain.append(cl)
            self._set_fat(new_chain[-1], self.eoc_val)
            if len(new_chain) >= 2:
                for i in range(len(new_chain) - 1):
                    self._set_fat(new_chain[i], new_chain[i + 1])

            for idx, cl in enumerate(new_chain):
                off = self._cluster_offset(cl)
                chunk = payload[idx * self.cluster_size : (idx + 1) * self.cluster_size]
                self.buf[off : off + self.cluster_size] = chunk.ljust(self.cluster_size, b"\x00")

        first_cl = new_chain[0] if new_chain else 0
        _, s_off = ent.dir_entries_locs[-1]
        struct.pack_into("<H", self.buf, s_off + 26, first_cl)
        struct.pack_into("<I", self.buf, s_off + 28, len(payload))
