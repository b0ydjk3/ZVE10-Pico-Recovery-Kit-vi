# ZVE10-Pico-Recovery-Kit-vi (macOS & Windows)

Bộ công cụ & cẩm nang tiếng Việt trực quan giúp tự cứu máy ảnh **Sony ZV-E10 (Gen 1, `ILCE-ZV-E10`)** bị soft-brick bằng mạch **Raspberry Pi Pico RP2040** qua giao diện BootROM USB-C (`stage1 -> stage2-flash`).

> **Upstream Credit & License (MIT):**  
> Dự án này được xây dựng dựa trên mã nguồn, firmware Pico (`zve10_uart_od`), payload `stage1`/`stage2-flash` và nghiên cứu BootROM/eMMC gốc của **[dino2048/zv-e10-toolkit](https://github.com/dino2048/zv-e10-toolkit)** (giấy phép **MIT**, xem [LICENSE](LICENSE)).  
> Các nghiên cứu nền tảng được kho gốc kế thừa: [DavidBuchanan314/ILCE-7M4-RE](https://github.com/DavidBuchanan314/ILCE-7M4-RE), [cokeenet/zve10-qemu](https://github.com/cokeenet/zve10-qemu), [xyzhangxin/sony-a6700-powerful](https://github.com/xyzhangxin/sony-a6700-powerful), [ma1co/Sony-PMCA-RE](https://github.com/ma1co/Sony-PMCA-RE).  
> Plugin liên quan: [nolan2628/ZVE10-Plugin](https://github.com/nolan2628/ZVE10-Plugin).  
> Bản hướng dẫn tiếng Việt, sơ đồ tương tác & đóng gói đa nền tảng (macOS / Windows) bởi **Ha Quang Hung** — [https://facebook.com/b0ydjk3](https://facebook.com/b0ydjk3).

---

## Cách sử dụng nhanh nhất cho người mới

1. **Tải về máy**: Bấm nút **Code → Download ZIP** ở góc trên bên phải của GitHub rồi giải nén ra màn hình Desktop (hoặc mở qua link **GitHub Pages** nếu chủ repo đã bật để xem trực tiếp 2 trang HTML tương tác trên trình duyệt).
2. **Mở file [`00_DOC_FILE_NAY_TRUOC.html`](00_DOC_FILE_NAY_TRUOC.html)** bằng Chrome / Safari / Edge để xem:
   - Giải thích tại sao phải dùng mạch Pico RP2040 & tại sao an toàn;
   - Bảng 7 món linh kiện (từ khóa Shopee / mẹo tìm mạch `JCD Type-C Male 24P` bằng hình ảnh trên Lazada);
   - Sơ đồ cắm dây 1:1 tương tác từng bước (và bản chi tiết [`SO DO CAM DAY CHI TIET - RP2040 - JDC type C.html`](SO%20DO%20CAM%20DAY%20CHI%20TIET%20-%20RP2040%20-%20JDC%20type%20C.html));
   - Hướng dẫn mở Terminal (macOS) / PowerShell & cài Zadig (Windows) + nút **Sao chép** từng câu lệnh.
3. Nếu không muốn bấm file HTML tải về, xem nhanh tài liệu Markdown tiếng Việt đầy đủ tại [`toolkit_fastboot/docs/beginner-assembly.vi.md`](toolkit_fastboot/docs/beginner-assembly.vi.md).

---

## Hình ảnh minh họa nhanh

| Sơ đồ cắm dây 1:1 (Pico RP2040 ↔ Breadboard ↔ JCD 24P) | Bo JCD Type-C Đực 24P (tìm mua theo ảnh) |
|---|---|
| ![Sơ đồ cắm dây 1:1](toolkit_fastboot/docs/images/wiring-jcd-24pin.png) | ![Bo JCD Type-C Male 24P](images/jcd_typec_male.jpg) |

| Phân biệt vòng màu điện trở `5.1kΩ` & `470Ω` | Sơ đồ nguyên lý mạch |
|---|---|
| ![Bảng vòng màu điện trở 5.1kΩ và 470Ω](toolkit_fastboot/docs/images/resistor-color-codes.png) | ![Sơ đồ nguyên lý mạch](toolkit_fastboot/docs/images/schematic-pico-usbc.png) |

---

## Cấu trúc thư mục

- `00_DOC_FILE_NAY_TRUOC.html` & `index.html`: Cẩm nang hướng dẫn tương tác bằng tiếng Việt cho cả **macOS** và **Windows**.
- `SO DO CAM DAY CHI TIET - RP2040 - JDC type C.html`: Trang tương tác soi chi tiết 6 sợi dây, mạch ngầm breadboard, sơ đồ nguyên lý, vòng màu điện trở & checklist.
- `AGENTS.md`: Quy trình & lằn ranh an toàn dành cho **AI Agent** nếu người không rành kỹ thuật nhờ AI hỗ trợ thao tác.
- `firmware/zve10_pico_od_reset.uf2`: Firmware `zve10_uart_od 15` (`-DOPEN_DRAIN`) biên dịch sẵn từ nguồn `dino2048/zv-e10-toolkit` để kéo thả vào ổ `RPI-RP2` của Pico. *(Lưu ý: kho công khai không chứa bất kỳ file firmware hay `kemco.txt` gốc nào trích từ máy ảnh Sony.)*
- `images/` & `img/`: Bộ ảnh phần cứng (`hardware.png`, `jcd_typec_male.jpg`, `24-pin-usbc.webp`, `breadboard.jpg`, `jump_key.jpg`, `pico-r3-pinout.svg`).
- `scripts/`: Bộ script Python thuần đa nền tảng (hỗ trợ macOS & Windows):
  - `test_pico_reset.py`: Kiểm tra kết nối Pico, bắn thử 1 xung Reset an toàn (0% ghi flash), hoặc thoát Stage 1 không cần tháo pin.
  - `inject_stage1.py`: Kích hoạt Stage 1 Fastboot (`18D1:4EE0`) qua Pico (hỗ trợ `--no-reset` cho Cold-Boot dự phòng).
  - `recover_nflasha2.py`: Cứu máy kẹt `/setting` (`nflasha2` — `dmode=3`, làm rỗng `preload`, đổi `warm.mode=2` trên chính `kemco.txt` của máy đó hoặc dùng `--kemco-orig` từ bản sao lưu riêng của bạn), tự sao lưu 2 lần & kiểm chứng SHA-256 100%.
  - `diagnose_and_backup.py`: Chẩn đoán chỉ đọc (`nflasha2`, `nflasha11`, `nflasha10`, đầu `nflasha5`, bảng phân vùng).
  - `backup_fastboot.py`: Sao lưu chỉ đọc các phân vùng trọng yếu hoặc toàn bộ 16 phân vùng người dùng (`SHA256SUMS` + `partition-layout.json`).
  - `flash_partition.py`: Nạp lại từng phân vùng người dùng từ ảnh `.bin` sạch cùng đời firmware (khóa cứng cấm ghi `boot0/boot1`).
  - `rollback_nflasha2.py`: Hoàn tác `nflasha2` về bản sao lưu `.bin` trước đó nếu cần.
- `toolkit_fastboot/`: Bộ nguồn chuẩn đồng bộ từ `dino2048/zv-e10-toolkit` (`fastboot/`), kèm đầy đủ bản dịch tiếng Việt (`.vi.md`).
- `requirements.txt`: Các thư viện Python (`pyserial`, `pyusb`, `libusb-package`).

---

## Quy tắc an toàn bắt buộc

1. Không nạp lẫn phân vùng hệ thống giữa 2 bản firmware (`2.02` và `2.03`), không chép chéo phân vùng hiệu chuẩn/serial từ máy khác.
2. Không chạm vào `nflashaB0` (`boot0`) và `nflashaB1` (`boot1`).
3. Trên bo `USB-C 24P`: không dùng chân `SGND`; nếu kích không nhận hãy thử đổi chân `GND` qua lại giữa `A1`, `A12`, `B1`, `B12` hoặc đổi `A6/A7` sang `B6/B7` (lật ngược đầu cắm 180°).
4. Tuyệt đối không đăng công khai các file sao lưu máy ảnh (`backups/*.bin`), BootROM dump hoặc file hệ thống trích từ máy ảnh Sony lên GitHub.

Không liên kết với hay được chứng thực bởi Sony. Xem [LICENSE](LICENSE).
