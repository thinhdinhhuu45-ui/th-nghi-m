# BÁO CÁO v5 — tối ưu theo đúng 4 tiêu chí: pin · tự thích ứng · chính xác · thực dụng

Ngày: 30/12/2026. File: **`FishFight_Bot_v5.exe`** (84 992 B, 1 file, không cài đặt, tự bấm SPACE). **Chưa từng chạy trên Windows/Roblox thật; không đạt 100 %.** Dừng ở mức đủ thực dụng, không tinh chỉnh thêm mô phỏng.

## 1. Pin (tiêu chí quan trọng nhất của bạn)

Trước đó bản v4 giữ `timeBeginPeriod(1)` **suốt từ lúc mở đến lúc thoát**. Theo [Microsoft Learn](https://learn.microsoft.com/en-us/windows/win32/api/timeapi/nf-timeapi-timebeginperiod), độ phân giải timer 1 ms có thể ngăn CPU vào chế độ tiết kiệm điện; [tài liệu đánh giá hiệu suất năng lượng của Microsoft](https://learn.microsoft.com/en-us/windows-hardware/test/assessments/results-for-the-idle-energy-efficiency-assessment) ước tính hạ timer từ 15,6 ms xuống 1 ms làm **pin hao nhanh thêm ít nhất 20 %**, và khuyến nghị chỉ bật trong lúc cần rồi trả lại ngay.

v5 sửa đúng chỗ đó:

| Thay đổi | Trước (v4) | Sau (v5) |
|---|---|---|
| `timeBeginPeriod(1)` | Bật lúc khởi động, tắt khi thoát/F10 tắt (giữ hàng giờ kể cả lúc đợi Roblox) | **Chỉ bật trong vòng đang đo/bấm**, tắt ngay khi kết thúc vòng, khi chờ vòng mới, mất focus, F10 tắt hoặc thoát |
| Nhịp poll dự phòng khi `DwmFlush` không hoạt động | Cố định `sleep_s(0.002)` → tối đa 500 lần thức/giây | Tự chọn **2–8 ms** theo chu kỳ khung đo được lúc mở → ít thức hơn khi màn hình 60 Hz |
| Chờ vòng mới / chờ Roblox / chờ phím F10,F12 | 15 ms / 150 ms / 40 ms | **25 ms / 150 ms / 80 ms** (giảm ~37–50 % số lần thức lúc nhàn rỗi; vẫn bấm F10/F12 trong ≤80 ms) |
| Ghi `FishFight_tau.txt` | Mỗi lượt bấm nếu τ đổi ≥0,5 ms | Tối đa **1 lần / 3 s** và chỉ khi đổi ≥1 ms (không ghi file liên tục) |

Thời gian xử lý ảnh không đổi: tìm thanh **0,8 ms**, đo khung **0,21 ms TB / 0,43 ms max** (`logs/run_all_v5.log`). Thực tế hao pin trên laptop **chưa đo được** vì chưa chạy trên Windows thật — các con số trên là cơ chế + tài liệu Microsoft, không phải số đo watt.

## 2. Tự thích ứng với máy của bạn

- **Tự đo nhịp máy lúc mở (`auto_pace`)**: 24 khung (~0,4 s), **không bấm phím, không ghi file**, tự đặt nhịp poll dự phòng theo màn hình 60/120/144/240 Hz và trạng thái `DwmFlush`. Không cần cấu hình, không thêm nút.
- **Tự học độ trễ τ** (Kalman, 5–120 ms) lưu lại giữa các phiên qua `FishFight_tau.txt`; tự bám nhịp render đổi 30↔60 Hz; tự dự phòng DPI per-monitor; tự phát hiện `SendInput` bị Windows chặn.
- **`calib` (tùy chọn)**: đo chu kỳ chụp, `DwmFlush`, và trễ vòng lặp phím trên máy thật → ghi `FishFight_calib.txt` để bạn gửi số về, rồi tôi chỉnh tiếp nếu cần.

## 3. Chính xác — tra cứu lại cái "100 %" trên mạng

Đã tra cứu: mọi kết quả "Auto Perfect / 100 %" (ZekeHub, Snowy Hub, Redz Hub; chạy qua executor Delta/Volt trả phí ~6–8 USD/tuần) là **bơm Lua vào client Roblox**, gọi thẳng hàm game — **không phải đọc màn hình**, vi phạm ToS và có nguy cơ ban. Các bot đọc màn hình công khai trên GitHub (`tsb-auto-fisher`, `roblox-fishit-autoperfect`, `GpoFishingMacro`, `fishing-helper`, `auto-perfect-fishit`) dùng Python/OpenCV, toạ độ cố định theo độ phân giải hoặc minigame khác (giữ thanh/click nhanh), **không bản nào công bố 100 % trúng vòng**; cụm "100% accurate" trong một README chỉ nói về đếm đúng số lần bắt/trượt.

Độ chính xác của v5 **giữ nguyên v3/v4** (core + harness **giống hệt từng byte**, chỉ đổi 23 dòng phần Windows):

| Chỉ số | Kết quả (log) |
|---|---|
| g4 seeds 1–4 | 4783/4800 = **99,65 %** (`fishfight_work/ab_bench_g4.log`, v3/v4) |
| Seed giữ lại 7–10 (chạy 1 lần) | 4784/4800 = **99,67 %**; sub 1595/1600 = 99,69 % (`logs/heldout_v5_g4.log`, `logs/heldout_v5_sub.log`) |
| Ảnh thật | ORIG/TRAN/DIM45/DIM30 **8/8**, sai số kim 0,01–0,02 px, **0/77 × 3 báo nhầm**; kim trắng 6/8 |
| Cổng | `python3 tests/run_all.py` → **RUN_ALL PASS 14/14** (12 cũ + 2 mới), hash bench `350d30c5…59e3` |

## 4. Thực dụng — đủ rồi thì dừng

- Đúng **2 nút**: **F10** bật/tắt, **F12** thoát. Không thêm menu, cấu hình, cửa sổ phụ, không bắt cài Python/thư viện.
- Vẫn 1 file exe, chỉ `SendInput 0x39`, không hook/inject/đọc bộ nhớ Roblox; quét an toàn qua `run_all.py`.
- Thêm vài KB code được phép (không ảnh hưởng pin); **không** thêm tính năng nào không phục vụ pin / tự thích ứng / chạy máy thật. Dừng ở đây, không tune mô phỏng tiếp.

## 5. Cần bạn làm để chốt

1. Mở Notepad → chạy `FishFight_Bot_v5.exe calib` → gửi `FishFight_calib.txt`.
2. Vào Roblox (cửa sổ/borderless, Maximum Frame Rate = 240, hạ đồ hoạ) → `FishFight_Bot_v5.exe dry` 1–2 trận.
3. Chạy thật ≥ 3 trận → gửi `FishFight_log.txt` + `FishFight_tau.txt`.

## 6. File + sha256

| File | Kích thước | SHA-256 |
|---|---|---|
| `FishFight_Bot_v5.exe` | 84 992 B | `a0715bea00bb68d3ca9427e7867c6e01f37ccb1b7e29c2ac70085dce85fc435c` |
| `src/fishfight.c` | 81 625 B | `9347736acb72d33105b6e0d495506d93d78a683e4d12caff2f2a77eaddf9ef37` |
| Bench lock | — | `350d30c5435b3c5f81b1735af8cccba8196a68ba7dbfbe14598ffaa7796a59e3` |
