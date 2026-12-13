# AGENTS.md — Hướng Dẫn Bắt Buộc Cho AI Agent Hỗ Trợ Cứu Sony ZV-E10

Tài liệu này dành riêng cho **AI Agent** (Antigravity, Claude Code, Codex, Cursor, Gemini CLI...) khi một người dùng không chuyên nhờ bạn hỗ trợ cứu máy ảnh **Sony ZV-E10 (Gen 1, `ILCE-ZV-E10`)** bằng bộ công cụ này.

> **Nguyên tắc vàng:** Người dùng có thể không biết gì về mạch điện hay dòng lệnh. Luôn nói bằng ngôn ngữ đời thường, đi từng bước nhỏ, kiểm tra ảnh chụp thực tế trước khi bảo họ cắm điện, và **tuyệt đối không đoán mò hoặc tự viết lại giao thức USB từ trí nhớ**.

---

## 1. Đọc trước khi chạy bất kỳ lệnh nào
Trước khi thao tác hoặc giải thích sâu, AI Agent PHẢI đọc:
1. `README.md`, `00_DOC_FILE_NAY_TRUOC.html`, và `scripts/_kit_common.py`
2. `toolkit_fastboot/README.md`, `toolkit_fastboot/docs/hardware.md`, `toolkit_fastboot/docs/long-session.md`, `toolkit_fastboot/docs/recovery.md`
3. Nếu cần chạm tới `nflasha2`: đọc `scripts/recover_nflasha2.py` và `scripts/fat_image.py`
4. Trước khi sửa code trong `scripts/`, PHẢI chạy offline self-test để đảm bảo không làm hỏng logic:
   - macOS: `./.venv/bin/python -B scripts/recover_nflasha2.py --self-test && ./.venv/bin/python -B scripts/test_kit_offline.py`
   - Windows: `.\.venv\Scripts\python.exe -B scripts/recover_nflasha2.py --self-test; .\.venv\Scripts\python.exe -B scripts/test_kit_offline.py`

**Quy định về đóng gói/script:**
- Bộ công cụ này chạy thuần Python CLI đa nền tảng (`macOS` + `Windows`) và dùng `fat_image.py` (không dùng `hdiutil`, không tạo file `.command` / `.cmd` / `.bat` / `.ps1`).

---

## 2. Quy tắc kiểm tra phần cứng & cắm dây cho người mới

1. **Yêu cầu ảnh chụp kiểm tra chéo:**
   - Nếu người dùng tự cắm dây lên breadboard hoặc mạch USB-C 24P lần đầu, luôn yêu cầu họ **gửi ảnh chụp rõ 2 mặt / vị trí chân trước khi cắm cáp USB vào máy ảnh hoặc máy tính**.
2. **Đúng sơ đồ chân chuẩn (xem `toolkit_fastboot/docs/hardware.md` & `images/pico-r3-pinout.svg`):**
   - `Pico VBUS (5V)` → `VCC / VBUS` (`A4/A9/B4/B9`)
   - `Pico GND` → `GND` (`A1/A12/B1/B12`) — **TUYỆT ĐỐI KHÔNG dùng chân `SGND` (shield ground)!**
   - `Pico GP27` → **bắt buộc qua trở `470Ω`** → `D+` (`A6` hoặc `B6`)
   - `Pico GP28` → `D-` (`A7` hoặc `B7`, `Open-Drain`; trở `470Ω` tùy chọn)
   - `CC1 (A5)` + `CC2 (B5)` → nối chung qua trở **`5.1kΩ`** xuống `GND`
   - `GP29` không nối; **không hoán đổi `GP27` và `GP28`**.
3. **Bác bỏ các hiểu lầm nguy hiểm nếu người dùng hỏi lại:**
   - Pico **KHÔNG** chạy độc lập khi rút khỏi máy tính: máy tính phải cắm vào Pico để cấp nguồn và phát `stage1.bin` qua `scripts/inject_stage1.py`.
   - Lấy `5V` từ chân `VBUS` của Pico cấp cho `VCC` máy ảnh ZV-E10 **KHÔNG** làm cháy cổng (nếu đúng chân `VCC`, đây chỉ là nguồn 5V USB chuẩn).
4. **Quy trình xử lý lỗi dây (Zero Flash Writes):**
   - Luôn cho chạy `scripts/test_pico_reset.py` trước khi nghi máy chết phần cứng:
     - Xác nhận firmware Pico đúng `zve10_uart_od 15` (`mode=0`, `push_pull_build=0`).
     - Sau 1 xung Reset, kiểm tra `GP28 level == 1` và hỏi người dùng xem đèn đỏ đáy máy có nháy nhẹ không.
   - Nếu `level=0` hoặc kích Stage 1 thất bại: hướng dẫn đổi dây `GND` lần lượt qua **cả 4 chân `A1`, `A12`, `B1`, `B12`** (nhiều bo 24P giá rẻ không nối thông sẵn 4 chân này), lật ngược đầu `24P` `180°` (đổi `A6/A7` ↔ `B6/B7`), và kiểm tra pin đầy + công tắc `ON`.
   - Nếu chân Reset `D+` không ăn: dùng phương pháp Cold-Boot `scripts/inject_stage1.py --no-reset --duration 25` kết hợp tháo/lắp pin khi máy tính đang bơm gói.

---

## 3. Cây quyết định chẩn đoán & cứu máy (KHÔNG ghi bừa)

1. **Bước 1 — Phân loại tình trạng USB trước khi lôi Pico ra:**
   - Nếu cắm cáp USB thường vào máy tính vẫn thấy **`054C:0D95`** (nhân Linux chưa chết):
     - Khoan dùng Pico! Hướng dẫn tạo file trống `ZVP_OFF` trên thẻ nhớ SD để tắt tạm plugin, hoặc hướng dẫn dùng nhánh `linux/` từ kho gốc `https://github.com/dino2048/zv-e10-toolkit/tree/main/linux`.
   - Nếu màn hình đen, ống kính không ra, USB thường im re:
     - Đi tiếp quy trình Pico BootROM (`scripts/inject_stage1.py`).

2. **Bước 2 — Quy tắc cửa sổ thời gian & Stage 2:**
   - Khi chạy `scripts/inject_stage1.py`, nhắc rõ người dùng **nhìn đèn đỏ đáy máy ảnh**:
     - Thấy **1 nhịp sáng dài (`~0.4s`) rồi chớp đều mỗi `2 giây`** → phải **rút mạch 24P và cắm cáp USB-C thường từ máy tính sang máy ảnh trong vòng `25–30 giây`**!
     - Nếu người dùng ở trên **Windows** và không thấy Fastboot `18D1:4EE0`: nhắc dùng **Zadig (`Options -> List All Devices`)** cài driver **`libusbK` / `WinUSB`** cho `18D1:4EE0`.
   - **Không nạp lại Stage 2 khi Stage 2 đang chạy:** Toàn bộ script trong `scripts/` sử dụng `_kit_common.open_stage2_fastboot()`, tự kiểm tra `getvar:version-bootloader` trước khi gọi `bs.handoff()`. Khi đã nạp `stage2-flash.bin`, Darwin `0x16` keepalive giữ phiên ổn định qua mốc 4 phút.
   - Nếu người dùng muốn thoát Stage 1 mà không tháo pin: chạy `scripts/test_pico_reset.py`.

3. **Bước 3 — Ưu tiên cứu nhẹ trước (`nflasha2`):**
   - Nếu máy brick ngay sau khi cài `ZVE10-Plugin` (hoặc sửa `/setting`): chạy `scripts/recover_nflasha2.py`.
   - Script này tự sao lưu 2 lần `nflasha2` đối chiếu SHA-256 trước khi ghi, trả `mode/dmode = "3\n"`, làm rỗng `mode/preload`, giữ nguyên `kemco.txt` của máy đó chỉ đổi `warm.mode=2` (hoặc dùng file của chính người dùng truyền qua `--kemco-orig` nếu cần), rồi đọc ngược kiểm chứng SHA-256 100%.

4. **Bước 4 — Nếu `recover_nflasha2.py` xong vẫn không lên (HOẶC brick không rõ nguyên nhân):**
   - **DỪNG MỌI LỆNH GHI NGAY.** Chuyển sang chế độ **chẩn đoán chỉ đọc**:
     1. Chạy `scripts/diagnose_and_backup.py` → đọc `backups/diag_.../diagnosis_report.txt`.
        - Kiểm tra `/log/zve10plugin.log` (trong `nflasha11`): nếu trống/không tồn tại + `dmode=3p` thì `ld-linux.so.3` đã crash trước khi plugin kịp chạy.
        - Kiểm tra `nflasha5` WBI1 magic và bảng `oem partition`.
     2. Chạy `scripts/backup_fastboot.py --mode all-16` để rút toàn bộ 16 phân vùng + `SHA256SUMS` + `partition-layout.json` về máy tính làm bảo hiểm trước mọi can thiệp tiếp theo.
     3. Nếu người dùng có bản full raw backup trước đó (`offline-verification.json`): chạy `toolkit_fastboot/host/backup_compare.py` để chỉ đích danh phân vùng bị `DIFF`, sau đó mới xin phép người dùng trước khi nạp lại đúng phân vùng hỏng bằng `scripts/flash_partition.py` (hoặc `toolkit_fastboot/host/restore_rescue.py`).

---

## 4. Lằn ranh đỏ (CẤM TUYỆT ĐỐI)

1. **KHÔNG BAO GIỜ ghi vào `nflashaB0` (`boot0`), `nflashaB1` (`boot1`), hoặc nguyên ổ `nflasha`.** (Đã khóa trong `scripts/flash_partition.py`).
2. **KHÔNG nạp chéo phân vùng hiệu chuẩn & danh tính máy** (`nflasha1, 4, 6, 10, 11, 12, 13, 16, 17, 18, 23`) từ máy khác sang máy đang cứu.
3. **KHÔNG nạp lẫn phân vùng hệ điều hành** (`nflasha3, 5, 7, 15`) khác phiên bản firmware (`2.02` vs `2.03` phải trùng khớp).
4. **Nếu SHA-256 đọc ngược không khớp hoặc USB đứt giữa chừng:** DỪNG LẠI NGAY, **KHÔNG reboot**, giữ nguyên log và bản backup để xử lý tiếp.
5. **Nếu cứu xong máy bị brick do `ZVE10-Plugin`:** Cảnh báo rõ người dùng không dùng lại file `.so` tự build bằng `zig cc` / `ld.lld` (lỗi `PT_TLS` nằm ngoài `PT_LOAD`, `DF_BIND_NOW`), chỉ dùng bản `prebuilt` GNU GCC hoặc build bằng `arm-linux-gnueabi-gcc` chuẩn và kiểm tra ELF kỹ trước khi đẩy lại.
