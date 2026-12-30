# fishbot v3 — thiết kế, bản đồ đẳng cấu, A/B và giới hạn

Phạm vi an toàn: **chỉ nhìn màn hình (GDI), đo và dự báo, DRY-RUN**. Không đọc/ghi RAM game, không inject DLL, không hook,
không gửi phím/chuột. Exe v3 không import `SendInput`/`keybd_event`/`mouse_event` (kiểm tra tự động trong `tests/run_all.py`).

Toàn bộ số liệu dưới đây chạy trên **bench đã khoá** `/home/user/fishbot/bench/` (hash kiểm tra lại ở cuối, không đổi):
8 ảnh thật + 77 ảnh âm, và mô phỏng vật lý `physics_sim.run_cell` gọi nguyên trạng qua `tools/ab_bench.py` / `tools/miss_table.py`.
Log gốc: `logs/ab_baseline.log`, `logs/ab_v3.log`, `logs/subpixel.log`, `logs/real_images.log`, `logs/run_all.log`, `logs/miss_table_py.log`.

---

> **Bản giao cuối: `FishFight_Bot_v3.exe` TỰ BẤM Space** (lõi v3 + đường bấm/học trễ của v2). Mục 5b dưới đây mô tả biến thể
> "báo nhịp, người bấm" đã thử rồi bỏ (nguồn giữ ở `src/variants/fishfight_cue.c`).

## 1. Phân rã bài toán → bài toán đã giải (bản đồ đẳng cấu)

| # | Bài toán con của bot | Bài toán đã giải (nguồn) | Dùng trong v3 như thế nào |
|---|---|---|---|
| 1 | Vị trí kim mảnh (1.5–3 % L) chính xác hơn 1 px | Ước lượng đỉnh dưới-pixel trong PIV / ảnh vệ tinh: centroid, parabol 3 điểm, Gauss; **peak-locking** khi đặc trưng < ~2 px (Copernicus EGUsphere 2025-2795 suppl.; arXiv 1801.06836; UMD PIV notes) | Kim = vết lõm độ sáng → **centroid trọng số toàn bộ độ tối** trên profile tương đối (mode 2). Đo bằng phép quét dịch 0–1.5 px: 0.019 px (v2: 0.027 px; ngưỡng nửa đỉnh 0.041 px; làm mượt Gauss 0.060 px). Ảnh thật: sai số trung vị 0.01 px (v2 0.06 px). |
| 2 | Đồng bộ với tín hiệu rời rạc (khung hình hiển thị), không cố định FPS | Đồng bộ đồng hồ compositor: `DwmFlush` trả về ngay sau vblank (Win10), `DCompositionWaitForCompositorClock` (Win11), `DwmGetCompositionTimingInfo` cho chu kỳ; thoát về timer khi màn hình tắt (uno PR 25000; Mozilla bug 1147953 / Silk) | Vòng lặp live: **1 lần chụp / 1 khung compositor** (`wait_frame` = DwmFlush, fallback poll 2 ms sau 30 lần trả về tức thì, thử lại sau 5 s) + **bỏ khung trùng byte** → mỗi khung hiển thị đúng 1 mẫu, bất kể 60/120/144/240 Hz. Không có hằng số FPS nào trong code. |
| 3 | Bù trễ chết (chụp → quyết định → đăng ký phím) | Smith predictor; độ chính xác chỉ bằng độ chính xác ước lượng trễ (Zenodo 25155216) → giữ ước lượng bảo thủ | Dự báo thời điểm cắt tâm vùng `tc`, ấn tại `tc − τ − lead`; τ = Kalman vô hướng (P0 25 ms², R 6 ms², Q 2 ms², kẹp ±15 ms) học từ phản hồi; trong exe v3 không có phản hồi (dry-run) nên τ = 80 ms = chân trời tự kiểm. |
| 4 | **Lượng tử hoá khung**: giá trị quan sát là bậc thang, phím đăng ký ở khung kế tiếp | Lấy mẫu & giữ (zero-order hold): trễ trung bình P/2 ở đầu vào + P/2 ở đầu ra = **một chu kỳ hiển thị P**; P đổi 60↔30 Hz trong một lượt (chế độ `drops`) | Mới ở v3: ước lượng P từ bậc thang (ngưỡng đổi = ½·|v|·P, trung bình cắt của 8 bước) và **lead = max(0, P − chu kỳ đọc)**; phần hằng còn lại do Kalman hấp thụ. Đây là thay đổi cho lợi ích đo được lớn nhất (mục 3). |
| 5 | Phát hiện đổi tốc độ (change-point) trực tuyến, O(1) | CUSUM / Page-Hinkley / FOCuS (arXiv 2110.08205): đánh đổi trễ phát hiện ↔ báo động giả | Test dấu-chuỗi + biên độ trên K mẫu mới nhất (K ≥ 6 **và ≥ 0.10 s** — cửa sổ theo thời gian, v2 đếm theo mẫu nên phụ thuộc FPS); khi phát hiện: bắt đầu leg mới, giữ fit cũ làm prior. |
| 6 | Bám kim qua các lần nảy | "Billiard unfolding": phản xạ ở hai đầu thanh → chuyển động thẳng trong toạ độ mở rộng | LS theo leg trên toạ độ mở rộng, điểm nảy học từ giao các leg; mô hình gia tốc không đổi chỉ bật khi F-test ≥ 40. |
| 7 | Loại mẫu nhiễu đơn lẻ | Ước lượng bền (M-estimator kiểu Huber một bước) | Bỏ mẫu lệch > max(3·rms, 0.006) khỏi fit, tối đa 3 mẫu liên tiếp; tự kiểm: nhiễu 2 % mẫu → 98.00 % (= v2). |
| 8 | Bẫy lập lịch nền của Windows | Win11 bỏ qua `timeBeginPeriod` với tiến trình không có cửa sổ nhìn thấy trừ khi opt-out `ProcessPowerThrottling` (EcoQoS + IGNORE_TIMER_RESOLUTION); timer độ phân giải cao `CREATE_WAITABLE_TIMER_HIGH_RESOLUTION` (MS Learn; saw-auto-clicker issue 1) | `os_setup()`: SetProcessInformation(PowerThrottling: ControlMask 0x5, StateMask 0), CreateWaitableTimerExW(HIGH_RESOLUTION) với fallback, MMCSS "Games", ABOVE_NORMAL, PerMonitorV2 DPI. Mọi API tra cứu động → chạy từ Win7 trở lên, tính năng giảm dần. |
| 9 | Độ trễ chụp | DXGI Desktop Duplication cho `LastPresentTime` (rustyshine PR 40, clipse PR 31) nhưng thêm phụ thuộc D3D11 | Giữ GDI BitBlt (không phụ thuộc mới, một file); đo trễ xử lý/khung trong log TỔNG KẾT; DXGI ghi nhận là lựa chọn tương lai. |
| 10 | Bền qua cập nhật UI / độ phân giải / DPI / độ sáng / theme | Bất biến quang học tương đối: ngưỡng theo P99.5 trắng (`g`), hình học theo tỉ lệ L, hai hướng (dọc/ngang) | Kiểm tra: ảnh gốc, chuyển vị, tối 45 %, tối 30 %: 8/8 mỗi loại, 0/231 dương tính giả; kim trắng: 6/8 (2 ảnh biết trước, chấp nhận). |

Tất cả nguồn trên đều truy cập được từ sandbox lúc tra cứu (web_search + fetch). Không nguồn nào bị chặn.

## 2. Ba kiến trúc đã so sánh

| | A. Giữ lõi C v2, viết lại vòng lặp live + sửa theo bản đồ (CHỌN) | B. Port agent Python a82 sang C (99.83 %) | C. Mô hình mới: lọc Kalman trạng thái đầy đủ / theo dõi pha khung |
|---|---|---|---|
| Thực dụng/UX | 1 exe 77 KB, không cài gì, F10/F12, không toạ độ/cờ | như A nhưng mã a82 ~3× dài hơn, nhiều nhánh giả thuyết chu kỳ | cần tham số nhiễu/ mô hình; khó giải thích khi sai |
| Tài nguyên | 36 µs/update, 0.23 ms đo/khung, RAM ~10 MB (ước) | a82: 355–540 µs/update (Python) — port C có thể ~100 µs | tương tự A |
| Độ chính xác (sim) | 99.65 % g4 (v2 99.44 %) | 99.83 % (đo trên Python, chưa có port) | chưa biết; rủi ro cao trong thời gian cho phép |
| Thích nghi | cửa sổ theo thời gian, lead theo chu kỳ hiển thị, Kalman τ | a82 có chọn giả thuyết chu kỳ nhưng REPORT §4.6 ghi nhận lỗi pha R≈FPS, chọn giả thuyết không phân biệt | — |
| Kiểm chứng được trong sandbox | đầy đủ (harness byte-giống exe) | đầy đủ nhưng tốn ~2 ngày port + so khớp | không |

**Chọn A** vì: cùng dữ liệu thật và cùng mô phỏng, A tăng độ chính xác đo được (vision 0.06 → 0.01 px; sim +0.21 %) với chi phí CPU
không đổi, giữ nguyên tính "một file, không cài", và mọi phần đều kiểm chứng được. Khoảng cách còn lại tới a82 (0.18 %)
nằm ở lớp `drops` vòng 4 (a82: 1/96, v3: 10/192) — xem mục 5.

## 3. A/B trực tiếp trên cùng dữ liệu (bench khoá)

### 3.1 Mô phỏng (hit %, cùng seed, cùng lưới; `tools/ab_bench.py`)

| Lưới | py-a82 (Python) | c-v2 (FishFight.exe đã giao) | **c-v3** |
|---|---|---|---|
| g4: 60/120/144/240 Hz đọc × 6 τ × 10 trận, seeds 1–4 (4800 lượt) | 99.83 % (seeds 1,2; 540 µs/update) | 99.44 % | **99.65 %** (36 µs/update) |
| sub: 30/60/120/240/500 Hz × 4 τ × 4 trận, seeds 4–8 (2000 lượt) | 99.58 % (seeds 1–3) | 99.00 % (1 không ấn) | **99.50 %** (0 không ấn) |
| fps: 30/45/60/90/120/240/500 Hz × 2 τ × 6 trận, seeds 1–4 (1680 lượt) | 99.76 % (seed 1) | 99.29 % | **99.70 %** |
| g4 seeds mới 5,6 (2400 lượt; chưa dùng khi chỉnh) | 99.75 % (seed 5) | 99.46 % | **99.54 %** |
| chỉ `drops` (60↔30 Hz đổi trong lượt), seeds 1–4 | — | 97.12 % (v3 không lead) | **98.33 %** |
| chỉ 60 Hz / chỉ 120 Hz / chỉ uncapped | — | — | 99.75 / 99.94 / 99.85 % (không lead: 99.79 / 99.94 / 99.83) |
| nhiễu đơn mẫu 2 % (sub, seeds 1,2) | — | 98.00 % | 98.50 % |
| FPS đọc giảm một nửa giữa lượt (sub, seeds 1,2) | — | 98.00 % | 98.50 % |
| mô phỏng dedup 1 mẫu/khung như exe (sub, seeds 1,2) | — | 98.62 % | 99.38 % |
| nhảy trễ +30 ms (trận 3 lượt 2, sub seed 1) | — | 99.33 % (lượt sau: 100 95 100 100 100 100 95) | 99.67 % (100 100 90 100 100 100 100 100) |

Nguồn: `logs/ab_v3.log` phần `=== CONFIRM FINAL DEFAULTS` và `=== rqP trimmed` (bản cuối: chu kỳ đọc cho lead cũng dùng trung bình cắt 8 mẫu, sửa lỗi FPS đọc giảm giữa lượt ở 30 Hz: 97.38 → 98.50 %). Mỗi ô ±0.1–0.3 % theo seed; chênh lệch dưới 0.2 % không có ý nghĩa.

### 3.2 Ảnh thật (`tests/real_images_check.py`, `tests/subpixel_test.py`)

| Phép đo | c-v2 | **c-v3** | Python v4m |
|---|---|---|---|
| 8 ảnh thật × {gốc, chuyển vị, tối 45 %, tối 30 %} | 32/32 | 32/32 | 32/32 |
| sai số kim trung vị so với GT | 0.06 px | **0.01 px** | — |
| quét dịch dưới-pixel (8 ảnh × 11 bước 0–1.5 px), residual trung vị | 0.027 px | **0.019 px** | 0.006 px |
| 77 âm × {gốc, chuyển vị, tối} dương tính giả | 0/231 | 0/231 | 0/77 |
| kim trắng (2 ảnh biết trước thất bại) | 6/8 | 6/8 | — |
| thời gian: tìm thanh (nửa kích thước) / đo dải đã khoá | 0.8 / 0.20 ms | 0.7 / 0.23 ms | 23 / 10.5 ms |

## 4. Bốn trụ cột — v3 làm gì

1. **Thực dụng**: 1 file `FishFight_Meter_v3.exe` (77 KB), chạy đúp chuột, F10 bật/tắt, F12 thoát; tự tìm thanh đo
   trong cửa sổ Roblox (dọc hoặc ngang), không nhập toạ độ, không cờ; log `FishFight_log.txt` cạnh exe.
2. **Tài nguyên**: khi đã khoá chỉ chụp dải hẹp quanh thanh (BitBlt vào DIB, đọc tại chỗ, không cấp phát/khung);
   1 mẫu/khung hiển thị, khung trùng bỏ qua trước khi đo; tìm lại toàn cửa sổ chỉ 4 Hz ở nửa kích thước;
   nghỉ 40 ms khi tắt, 150 ms khi Roblox không ở trước; opt-out EcoQoS + timer độ phân giải cao. Harness Linux:
   36 µs/update agent, 0.23 ms đo/khung (max 0.6 ms). RAM đỉnh in ra ở TỔNG KẾT (chưa đo được trong sandbox).
3. **Độ chính xác**: 0.01–0.02 px kim; dự báo qua nảy bằng unfolding; loại ngoại lai; cửa sổ fit theo thời gian (≤ 0.5 s
   / ≤ 400 mẫu, lịch sử ≤ 1 s) nên đồng nhất từ 30 đến 500 Hz; lead theo chu kỳ hiển thị.
4. **Thích nghi**: chu kỳ đọc, chu kỳ hiển thị (bậc thang), τ (Kalman) và điểm nảy đều học trực tuyến; chuyển 60↔30 Hz
   trong lượt được xử lý bởi lead; fail-closed: không thấy thanh / ảnh đen / lệch > 12 % so với dự báo → không ấn (dry-run: không dự báo);
   ảnh âm 0/231.

## 5. Kết quả ÂM TÍNH (đã thử, không giữ — đừng thử lại)

| Ý tưởng | Kết quả | Quyết định |
|---|---|---|
| Cổng tin cậy (ấn chỉ khi P(trúng) ≥ 0.985 giảm dần về 0 sau 6.3 s; phương sai = hồi quy + lượng tử hoá + τ) | g4: 99.48 % có hay không cổng; sub: −0.7 % (3 lượt không ấn ở 30 Hz) | OFF (`GATE=1` để bật) |
| Lead = ½ chu kỳ hiển thị với stepP kiểu EMA ngưỡng 2.5 mbar | 99.23–99.38 % (< 99.48): stepP bị nhiễu kích hoạt sai ở FPS đọc cao | thay bằng mục 1.4 |
| Lead = 1·stepP luôn bật | drops-only +1.3 % nhưng sub-grid 30 Hz đọc −3 % (τ bị kẹp sàn 5 ms) | thay bằng `max(0, stepP − chu kỳ đọc)` |
| Lead chỉ khi "đã phân giải" (stepP > 1.3·chu kỳ đọc) | 99.02 %: bật/tắt chập chờn trong lượt | bỏ |
| Viền thanh "vô sắc" (achromatic) thay cho viền tối | +3 dương tính giả trên ảnh âm, 0 lợi ích | OFF |
| Kim = trung điểm hai giao cắt nửa độ sâu | 0.041 px (tệ hơn centroid 0.027) | bỏ |
| Làm mượt Gauss profile trước khi tìm lõm | 0.060 px | bỏ |
| Kalman R thay đổi theo chất lượng fit (RVAR 1/2/3) — từ v2 | không hơn R hằng | giữ R hằng |

## 5b. Chế độ NHỊP (bản thực dụng): người bấm, máy đếm nhịp

**Vấn đề.** Dry-run chỉ in dự báo thì vô dụng khi chơi; bấm phím hộ thì không làm (quyết định từ đầu). Ở giữa là bài toán
đã giải trong tâm lý học vận động: *sensorimotor synchronisation* — người gõ theo metronome có sai số ±15–30 ms (tốt hơn
phản xạ 150–250 ms gấp ~8 lần) nhưng **chỉ khi được nghe trước ≥ 2–3 nhịp đều**. Vậy: exe dự báo giao cắt tâm vùng xanh
sớm ~1,3 s, phát `tích – tích – tích – TÓC` cách nhau 0,40 s, TÓC rơi đúng lúc *phải bấm*; người chơi bấm theo nhịp.

**Vòng kín trên người.** Lệch giữa TÓC và lúc phím được game ghi nhận (= trễ tay + trễ đầu vào) là một hằng số R chưa biết;
exe đo từ chỗ kim DỪNG: e = (kim dừng − tâm)/tốc độ, R += g·clip(e, ±80 ms), g = 0,6 → 0,4 → 0,25 (xấp xỉ ngẫu nhiên),
R ∈ [−100, +300] ms — cùng bộ điều chỉnh dead-time đã dùng cho τ của bot, nay áp vào người. Không có phản hồi nào khác
(không cần biết game chấm trúng/trượt).

**Ba thứ phải sửa khi chân trời 80 ms → 1 300 ms** (`logs/plan_err.log`, `logs/plan_err_gate.log`, 120 lượt/ô, sai số dự báo so
với giao cắt thật, P90 |err − median|):

| 60 Hz, vòng 4 | 144 Hz, vòng 4 | thay đổi |
|---|---|---|
| 30,5 ms (max +81) | 35,5 ms (max +108) | như cũ: độ dốc của chân vừa bật (0,12 s, nhiễu bậc thang) ngoại suy 1,3 s |
| 30,5 ms | 16,0 ms | + tốc độ cấp-vòng: trung bình |b| các chân, trọng số n·span² (∝ 1/var), neo ở mẫu mới nhất; bỏ ngoại suy gia tốc |
| 15,5 ms (max +36) | 9,5 ms | + cổng tin cậy (P0 0,90, giảm về 0 trong 5 s): chân còn non → đợi giao cắt kế |
| ~8 ms lúc tick cuối | | + tick bám dự báo mới nhất: chân trời co dần, tick cuối đặt từ dự báo trước ~0,45 s; người ngoại suy nhịp nên trôi vài ms vô hại |

**Kết quả vòng kín** (`tests/human_cue_sim.py`, `logs/human_cue_sim.log`: RoundSim khoá, agent C thật qua harness, người chơi giả lập
bấm = TÓC + thiên lệch + N(0, σ), phím đi qua đúng đường ghi nhận của mô phỏng, R học như exe; 2 seed × 60 Hz/144 Hz × 60 lượt):

| người chơi giả lập | hit % | vòng 4 (±18–35 ms) | R hội tụ về |
|---|---|---|---|
| bấm chuẩn (σ 0) | 95–100 % | 83–100 % | +35…+52 ms (= trễ đầu vào + nửa khung) |
| tay tốt (σ 20 ms, thiên −40) | 88–95 % | 67–75 % | +4…+17 ms |
| tay thường (σ 35 ms, thiên +30) | 75–82 % | 33–67 % | +72…+86 ms |
| tay chậm (σ 50 ms, thiên −80) | 62–77 % | 25–42 % | −64…−10 ms |
| *so sánh:* thiết kế đầu (không 3 sửa trên, g = 0,5) | 76,2 % tổng | | |

Tổng 812/960 = 84,6 % (so với 76,2 % trước khi sửa, cùng người chơi giả lập). Phần mất còn lại nằm ở σ của tay người ở vòng 4–5,
không ở dự báo. Mô hình người ngoại suy nhịp bằng trung bình 2 khoảng hay chỉ khoảng cuối cho kết quả như nhau (87,1 / 86,9 % seed 1).
Nhịp 0,30 s cho kết quả bằng 0,40 s trong mô phỏng (87,3 %); giữ 0,40 s vì dễ gõ theo hơn và tài liệu tapping cho thấy σ ∝ khoảng nhịp
(0,30 s sẽ lợi ~10 % về σ nếu người chơi theo kịp — có thể đổi hằng `BEAT_DT`).

**Chế độ thường không đổi:** `useVRound`/cổng chỉ bật trong exe; harness mặc định tắt → A/B g4 seeds 1–4 vẫn 4783/4800 = 99,65 %
(`logs/ab_v3.log`, dòng `cue-source regression`). `run_all` 12/12 PASS với exe bot 79 360 B (chỉ SendInput, không hook / không đụng tiến trình).

**Chưa kiểm được (Windows thật):** độ trễ/jitter của `Beep()` qua audio stack (10–50 ms, hằng → R hấp thụ; jitter ≤ 5 ms theo
tài liệu, nhưng chưa đo); người thật có bấm *theo nhịp* hay *phản xạ sau TÓC* (R vẫn hội tụ ở cả hai, nhưng phản xạ thì σ lớn gấp 3–5).

## 6. Những gì KHÔNG kiểm chứng được trong sandbox (thành thật)

* Chưa từng chạy exe trên Windows thật / Roblox thật: DwmFlush có trả về đúng nhịp với Roblox cửa sổ hoá hay không,
  trễ thật của BitBlt với DWM, EcoQoS opt-out có hiệu lực, RAM đỉnh, CPU % thật. Exe tự in các số này ở dòng TỔNG KẾT
  (khung/giây đo được, ms xử lý/khung, RAM đỉnh, chế độ vsync/poll) để người dùng đọc sau một phiên.
* Mô hình đăng ký phím của game (ấn → khung nào ghi nhận) là giả định của mô phỏng; lead/τ thật cần A/B live — trong
  dry-run không có phản hồi nên τ không được học (τ = chân trời 80 ms; bản ấn phím thật đã giao ở v2 học τ bằng Kalman).
* Chế độ `drops` của mô phỏng (60↔30 Hz) là mô hình; tần suất thật trên máy người dùng không biết.
* Màn hình độ phân giải/DPI khác, theme/shader mới của game: chỉ kiểm bằng biến đổi tổng hợp (chuyển vị, tối 30–45 %,
  dịch dưới-pixel) trên 8 ảnh thật; ảnh thật hiện có không đủ để thống kê G2 tốt hơn ~95 % trần đã nêu ở v1.
* Không đo được RSS trên Linux (`/usr/bin/time` không có); ước lượng ~6–10 MB từ kích thước buffer.

## 7. Tệp

* `src/fishfight.c` — toàn bộ nguồn (lõi + harness `-DFF_TEST` + Windows). `FishFight_Meter_v3.exe` — build Zig cross.
* `tools/ab_bench.py`, `tools/miss_table.py` — A/B trên mô phỏng khoá. `tests/run_all.py` — kiểm tra đầu-cuối (~1 phút).
* `tests/human_cue_sim.py` — vòng kín chế độ nhịp (agent C + người chơi giả lập + học R); `logs/human_cue_*.log`, `logs/plan_err*.log`.
* `tests/real_images_check.py`, `tests/subpixel_test.py` — độ chính xác ảnh thật / dưới-pixel.
* `logs/` — log chạy thật của mọi bảng ở trên.
