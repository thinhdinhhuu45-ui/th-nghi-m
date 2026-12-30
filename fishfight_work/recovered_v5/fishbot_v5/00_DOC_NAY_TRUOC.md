
---

## 11. BỔ SUNG v4 (29/12/2026) — GIA CỐ (HARDENED)

* Sản phẩm mới: `FishFight_Bot_v4.exe` (84 992 B, sha256 `acb925ed252bb94355b1b649114bc46e55b3223029d13b73986a9061ce9b39dd`), vẫn **1 file, không cài đặt, tự bấm SPACE qua SendInput 0x39**, nguồn vẫn **1 file** `src/fishfight.c`. Chi tiết: `BAO_CAO_v4.md`, `PROGRESS.md`, `logs/`, `SHA256SUMS_v4.txt`.
* Lõi dự đoán **giữ nguyên v3**: 10 giả thuyết timing mới đã A/B trên dev seeds 1–6, không cái nào đạt +0,05 điểm nên đều hoàn tác (`logs/ab_v4.log`). Trên seed giữ lại 7–10: v3 = v4 = **4784/4800 = 99,67 %** (g4), 1595/1600 = 99,69 % (sub), CPU 57 µs (`logs/heldout_*`).
* Cải tiến sẵn sàng máy thật: kiểm tra `SendInput` trả về (chặn bấm hụt do UIPI), fallback DPI per-monitor qua `shcore.dll`, cân bằng `timeBeginPeriod/EndPeriod`, reservoir thống kê LCG, và lệnh **`FishFight_Bot_v4.exe calib`** đo chu kỳ chụp / DwmFlush / trễ vòng lặp phím trên máy thật (ghi `FishFight_calib.txt`; mở Notepad trước khi chạy).
* `run_all.py` được mở rộng lên **13/13 PASS** (12 kiểm tra cũ không đổi + kiểm tra v4 + in sha256 exe); bench vẫn khoá `350d30c5…59e3`. **Vẫn chưa từng chạy trên Windows/Roblox thật, không có 100 %.**

---

## 12. BỔ SUNG v5 (30/12/2026) — tối ưu pin / tự thích ứng / thực dụng

* `FishFight_Bot_v5.exe` (84 992 B, sha256 `a0715bea00bb68d3ca9427e7867c6e01f37ccb1b7e29c2ac70085dce85fc435c`): lõi thị giác + dự đoán **giống hệt v4 từng byte**, chỉ đổi 23 dòng phần Windows. Chi tiết `BAO_CAO_v5.md`.
* **Pin**: `timeBeginPeriod(1)` chỉ bật trong vòng đang đo/bấm (tắt khi chờ/mất focus/F10/off/thoát); poll dự phòng tự chọn 2–8 ms theo nhịp màn hình; chờ nhàn rỗi 25 ms (thay 15 ms), chờ phím 80 ms (thay 40 ms); ghi `FishFight_tau.txt` tối đa 1 lần/3 s. Căn cứ: Microsoft Learn về `timeBeginPeriod` và Idle Energy Efficiency Assessment (1 ms ⇒ hao pin thêm ≥20 %).
* **Tự thích ứng**: `auto_pace()` đo 24 khung lúc khởi động (không bấm phím, không ghi file) để chọn nhịp poll; giữ tự học τ, bám nhịp 30↔60 Hz, DPI fallback, `SendInput` check, `calib`.
* **Thực dụng**: vẫn 2 nút F10/F12, 1 file, không cài đặt, dừng không tinh chỉnh thêm. `run_all.py` **14/14 PASS**, bench `350d30c5…59e3`; seed 7–10: 4784/4800 = 99,67 % (g4), 1595/1600 = 99,69 % (sub). **Chưa chạy Windows/Roblox thật, không 100 %.**
