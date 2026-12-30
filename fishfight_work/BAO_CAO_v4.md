# BÁO CÁO v4 — Bot FishFight (GIA CỐ / HARDENED)

Ngày: 29/12/2026. **Kết luận: GIA CỐ (HARDENED)** — không tăng độ trúng trên mô phỏng, nhưng bot sẵn sàng cho máy thật hơn và có công cụ đo trễ thực tế. **Chưa từng chạy trên Windows/Roblox thật**; mọi con số dưới đây đều từ mô phỏng đã khoá hash và 8 ảnh thật, không phải từ game thật. **Không đạt 100 %** (và không ai đạt 100 % bằng cách đọc màn hình).

---

## 1. Kết quả (seed giữ lại 7–10, chạy đúng một lần cuối)

Lệnh: `python3 tools/ab_bench.py c bin=/home/user/.cache/fftest{3,4} grid=g4 seeds=7,8,9,10` (`logs/heldout_v3_g4.log`, `logs/heldout_v4_g4.log`), `grid=sub` (`logs/heldout_v3_sub.log`, `logs/heldout_v4_sub.log`) và `python3 tools/miss_table.py c bin=... seeds=7,8,9,10` (`logs/heldout_v3_modes.log`, `logs/heldout_v4_modes.log`, bảng gộp `logs/heldout_table.txt`).

| Chế độ / vòng | v3 | v4 | Chênh |
|---|---|---|---|
| **TỔNG g4** | 4784/4800 = **99,67 %** | 4784/4800 = **99,67 %** | 0,00 |
| TỔNG sub (30–500 Hz) | 1595/1600 = 99,69 % | 1595/1600 = 99,69 % | 0,00 |
| CPU agent | 58 µs/lần | 57 µs/lần | −1 µs |
| Chế độ 60 fps | 1437/1440 = 99,79 % | 1437/1440 = 99,79 % | 0 |
| Chế độ 120 fps | 1439/1440 = 99,93 % | 1439/1440 = 99,93 % | 0 |
| Chế độ giật 60↔30 (`drops`) | 949/960 = 98,85 % | 949/960 = 98,85 % | 0 |
| Chế độ không giới hạn | 959/960 = 99,90 % | 959/960 = 99,90 % | 0 |
| Vòng 1 | 960/960 = 100,00 % | 960/960 = 100,00 % | 0 |
| Vòng 2 | 959/960 = 99,90 % | 959/960 = 99,90 % | 0 |
| Vòng 3 | 959/960 = 99,90 % | 959/960 = 99,90 % | 0 |
| Vòng 4 | 958/960 = 99,79 % | 958/960 = 99,79 % | 0 |
| Vòng 5 | 948/960 = 98,75 % | 948/960 = 98,75 % | 0 |

Trong 16 lượt trượt của cả hai bản: 10 lượt nằm ở `drops` vòng 5, còn lại rải rác ở vòng 2–5. Cả hai đều có `no-press 1`; `oracle` là trần lý thuyết của mô phỏng (được tính để đối chiếu), **không phải độ trúng của bot**. Dòng "vòng 1: 960/960" chỉ đúng riêng vòng 1 trên mô phỏng; **tổng thể bot không đạt 100 %** (99,67 %).

Cổng đầu-cuối: `python3 tests/run_all.py` → **RUN_ALL PASS 13/13** (v3: 12/12), ảnh thật ORIG/TRAN/DIM45/DIM30 8/8, 0/77 báo nhầm × 3 biến thể, sub-pixel 0,019 px, **hash bench `350d30c5…59e3` nguyên vẹn** (`logs/run_all_v4.log`).

---

## 2. Thay đổi (chỉ phần Windows + công cụ đo; lõi dự đoán giữ nguyên v3)

Tất cả nằm trong **1 file** `src/fishfight.c`, biên dịch ra **1 file exe** `FishFight_Bot_v4.exe` (84 992 B), không thêm thư viện hay cài đặt; vẫn chỉ `SendInput` mã quét `0x39`, không hook/inject/đọc bộ nhớ Roblox, vẫn giữ F10/F12, `FishFight_tau.txt`, `FishFight_log.txt`, từ chối khung đen và kiểm tra cửa sổ Roblox ở trước mặt.

| Đổi | Lý do theo tài liệu Win32 |
|---|---|
| Kiểm tra giá trị trả về của `SendInput(1, &in, sizeof in) == 1` | Theo docs, `SendInput` trả `0` khi thất bại (ví dụ UIPI chặn tiến trình quyền thấp gửi phím vào Roblox chạy quyền cao). Trước đây vẫn tăng `nPress` và đưa phản hồi sai vào bộ lọc τ; nay không tính lượt bấm đó và in cảnh báo một lần. |
| Thêm fallback `shcore.SetProcessDpiAwareness(2)` giữa `SetProcessDpiAwarenessContext(-4)` và `SetProcessDPIAware()` | API per-monitor DPI V2 chỉ có từ Win10 1703; trên Win8.1+/màn hình DPI khác nhau, shcore vẫn cho per-monitor awareness trước khi lùi về system-DPI. |
| Cân bằng `timeBeginPeriod(1)` / `timeEndPeriod(1)` bằng cờ `g_mmTime` | Docs yêu cầu các cặp này đi thành cặp; trước đây tắt bằng F10 rồi thoát bằng F12 gọi `timeEndPeriod` thừa. |
| Thay `rand() % 256` bằng LCG trong reservoir thống kê | CRT `rand()` khởi tạo với seed 1 mỗi lần chạy → luôn ghi đè cùng một nhóm ô, làm sai lệch trung vị/p90 trong dòng TỔNG KẾT. |
| Lệnh mới `FishFight_Bot_v4.exe calib` | Đo trên máy thật: chu kỳ chup (trung vị/p90/max, ~fps), số lần `DwmFlush` trả về ngay, tần số quét `DWM_TIMING_INFO`, và trễ vòng lặp `SendInput(0x39) → GetAsyncKeyState(VK_SPACE)` (10 lần). Ghi vào `FishFight_calib.txt`. Không dùng hook hay đọc bộ nhớ; tự bỏ qua phần bấm phím nếu Roblox đang ở trước mặt (mở Notepad rồi chạy `calib`). |
| `tests/run_all.py` trỏ tới nguồn v4, thêm kiểm tra thứ 13 (`v4 calib + Win32 hardening`), in sha256 exe; 12 kiểm tra cũ giữ nguyên, không nới ngưỡng | Đảm bảo mọi cổng chạy đúng trên nguồn cuối cùng, có bằng chứng sha256. |

---

## 3. Đã thử nhưng không ăn (10 giả thuyết lõi timing, dev seeds 1–6)

Baseline dev seeds 1–6: **7172/7200 = 99,61 %** (`logs/dev_baseline.log`). Mỗi giả thuyết là một cơ chế khác nhau, A/B bằng `python3 tools/ab_bench.py c bin=/home/user/.cache/fftest4_exp grid=g4 seeds=1,2,3,4,5,6` với cờ môi trường đọc bằng `atoi` (`logs/ab_v4.log`, script `logs/run_hypotheses.sh`). Ngưỡng giữ: ≥ +0,05 điểm (tức ≥ 7176/7200) và không chế độ nào −0,10. **Không giả thuyết nào đạt → tất cả hoàn tác**, lõi v4 y hệt v3.

| Giả thuyết | Cờ | TOTAL | Kết quả |
|---|---|---|---|
| H0 baseline (cờ = 0) | — | 7172/7200 = 99,61 % | chuẩn |
| H1 chốt chu kỳ khung hình về 30/60/120/240 Hz | `HSNAP=1` | 7163/7200 = 99,49 % | bỏ |
| H2 xóa lịch sử khi đổi nhịp render 30↔60 Hz | `HSWITCH=1` | 7147/7200 = 99,26 % | bỏ |
| H3 mở lại Kalman khi sai số trễ đột ngột lớn | `HKALFAST=1` | 7164/7200 = 99,50 % | bỏ |
| H4 kẹp điểm nảy vật lý vào [0,0,06]/[0,94,1] | `HBOUNDS=1` | 7172/7200 = 99,61 % | không lợi |
| H5 trộn tốc độ cả vòng vào chân mới | `HVROUND=1` | 7172/7200 = 99,61 % | không lợi |
| H6 phát hiện đổi tốc độ sớm hơn (K=4) | `HCHGEARLY=1` | 7173/7200 = 99,62 % | +1 lượt, dưới ngưỡng → bỏ |
| H7 khớp theo sự kiện khung hình (bỏ bậc thang đọc) | `HFRAMEFIT=1` | 7166/7200 = 99,53 % | bỏ |
| H8 nới ngưỡng F-test mô hình gia tốc (40→10) | `HCAFTHR=10` | 7168/7200 = 99,56 % | bỏ |
| H9 theo dõi mép vùng xanh nhanh hơn (median-3) | `HZONE3=1` | 7172/7200 = 99,61 % | không lợi, CPU tăng |
| H10 chốt lại τ bằng trung vị sai số khi có ngoại lệ | `HTAUMED=1` | 7167/7200 = 99,54 % | bỏ |

Mở rộng ảnh thật (S4(c)): thử 4 truy vấn tìm ảnh mới — `Roblox Fish Fight minigame SLAP green zone bar needle screenshot`, `Roblox Fisch fishing minigame green bar press space screenshot`, `Blox Fruits "Fish Fight" "SLAP" bar green needle press space`, `Roblox Fish Fights minigame meter bar guide how to play` — tải 17 ảnh ứng viên. **0 ảnh mới dùng được**: các ảnh có thanh đều trùng từng pixel với 8 ảnh đã khoá (`spot_ui.jpg`, `gamersberg_bar.webp`), số còn lại là game khác (Fisch) hoặc cảnh chơi không có thanh. Không đủ 5 ảnh để lập bộ đối chiếu mới; bench giữ nguyên.

---

## 4. Chưa kiểm chứng

* **Chưa chạy exe trên Windows thật / Roblox thật** (chỉ biên dịch chéo bằng Zig 0.13.0 và chạy mô phỏng + 8 ảnh thật trong sandbox Linux). Chưa biết `DwmFlush` có đúng nhịp với Roblox cửa sổ hoá không, độ trễ BitBlt/DWM thật, EcoQoS, RAM đỉnh, CPU %, DPI ≠ 100 %, nhiều màn hình, fullscreen độc quyền, theme mới, kim sáng màu (2/8 ảnh thật lỗi), focus phím và anti-cheat.
* Mô hình đăng ký phím của game trong mô phỏng là giả định; chỉ số `lech tam`, `tre` và `calib` trên máy thật mới trả lời được.
* Con số Python tham chiếu (99,83–99,88 %) là **trần của mô phỏng**, không phải số của exe, và không nên dùng để quảng cáo.

---

## 5. Cách chạy thử trên Windows (không cần cài gì)

1. Copy **duy nhất** file `FishFight_Bot_v4.exe` vào thư mục bất kỳ. Đặt Roblox ở chế độ cửa sổ/borderless, vào Settings → **Maximum Frame Rate = 240**, hạ đồ hoạ để fps không giật.
2. Mở Notepad (để không phải Roblox ở trước mặt), chạy `FishFight_Bot_v4.exe calib` → gửi lại nội dung màn hình / file `FishFight_calib.txt` (chu kỳ chup, DwmFlush, trễ vòng lặp phím).
3. Vào Roblox, chạy `FishFight_Bot_v4.exe dry` 1–2 trận: kiểm tra có dòng "Thấy thanh đỏ", fps đo được, ms/khung; bot **không bấm phím** ở chế độ này.
4. Chạy `FishFight_Bot_v4.exe` (không đối số) ≥ 3 trận thật. F10 bật/tắt, F12 thoát và in TỔNG KẾT.
5. Gửi lại `FishFight_log.txt` (và `FishFight_tau.txt`) để chẩn đoán theo log thực tế: `lech tam` lệch cùng dấu → τ chưa hội tụ; trượt dồn vòng 4–5 → fps giật; không có dòng BAM → không tìm thấy thanh.

---

## 6. File + sha256

| File | Kích thước | SHA-256 |
|---|---|---|
| `FishFight_Bot_v4.exe` | 84 992 B | `acb925ed252bb94355b1b649114bc46e55b3223029d13b73986a9061ce9b39dd` |
| `src/fishfight.c` | 79 901 B | `cd393a0137d0d37e48383be08940b47dd16134ec7b25521598932fff1440661a` |
| `FishFight_Bot_v3.exe` (đối chiếu, giữ nguyên) | 79 360 B | `f2a95006989addf40d365f50b8f432649ed8d550523c33d172def0955233fef9` |
| Bench lock `/home/user/fishbot/BENCH_LOCK.sha256` | — | root `350d30c5435b3c5f81b1735af8cccba8196a68ba7dbfbe14598ffaa7796a59e3` |

Xem thêm `SHA256SUMS_v4.txt`, `PROGRESS.md` và toàn bộ log trong `logs/`. Các lệnh build đúng như `00_DOC_NAY_TRUOC.md` §5, chỉ đổi tên file đầu ra thành `FishFight_Bot_v4.exe`; Zig 0.13.0 lấy từ wheel PyPI `ziglang==0.13.0`.
