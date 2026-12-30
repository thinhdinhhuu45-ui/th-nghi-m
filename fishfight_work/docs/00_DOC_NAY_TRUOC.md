# BÀN GIAO — Bot FishFight (Roblox) tự bấm SPACE khi kim vào vùng xanh

Tài liệu cho người hoặc AI tiếp nhận. **Đọc file này trước**, rồi mới mở các thư mục 01–05.
Ngày bàn giao: 29/12/2026. Mọi số liệu trong đây đều có log kèm theo trong `04_log/`.

> **English summary for AI agents.** This folder is the complete hand-over of a screen-reading bot for the Roblox
> "Fish Fight / Slap" fishing meter: a vertical red–yellow–green bar with a bouncing needle; the player must press
> SPACE while the needle is inside the green zone (5 rounds per match, each round faster and narrower).
> Deliverable: `01_bot/FishFight_Bot_v3.exe` (single 79,360-byte Windows x64 exe, no installer, no dependencies).
> It captures the screen (GDI BitBlt, paced by DwmFlush), finds the bar, measures the needle to 0.02 px,
> fits the needle trajectory (per-leg least squares in unfolded coordinates + change-point test), predicts the
> zone-centre crossing, presses SPACE itself via `SendInput` scan-code 0x39 ahead of time by the learned machine
> latency τ (scalar Kalman, persisted in `FishFight_tau.txt`), reads the frozen needle after the press and logs
> TRUNG/TRUOT. Locked physics benchmark: **99.65 % hits (4783/4800)**; Python reference ceiling 99.83–99.88 %;
> naive "press when needle enters green" = 69 %. **Never executed on real Windows/Roblox** (built in a Linux
> sandbox with Zig cross-compile) — the only meaningful remaining work is a real-machine run + reading
> `FishFight_log.txt`. Further simulator tuning is over-fitting (§7). Source of truth: `02_code_v3/fishfight.c`.

---

## 0. Tóm tắt 10 dòng

1. **Game:** minigame câu cá trong Roblox (Fish Fight / "SLAP!"): thanh dọc đỏ → vàng → **xanh lá** → vàng → đỏ, một cây kim
   (vạch tối mỏng) chạy lên xuống. Bấm SPACE khi kim nằm trong vùng xanh. 1 trận = 5 vòng; mỗi vòng kim nhanh hơn
   (×1,12–1,22) và vùng xanh hẹp hơn (×0,68–0,78). Xem ảnh thật trong `03_anh/anh_goc/`.
2. **Sản phẩm cuối:** `01_bot/FishFight_Bot_v3.exe` — 1 file, không cài gì, Windows 64-bit. Tự chụp màn hình → tìm thanh →
   đo kim → dự đoán → **tự bấm SPACE** → đọc kết quả → tự học độ trễ máy. Hướng dẫn dùng: `01_bot/HUONG_DAN_DUNG.md`.
3. **Độ chính xác trên mô phỏng chuẩn (bench đã khoá hash):** 99,65 % (4783/4800 lượt). Vòng 1–3: 100 %, vòng 4: 99,7 %,
   vòng 5: 98,6 %. Game 60 fps: 99,75 %; 120 fps: 99,94 %; fps giật 60↔30: 98,33 %.
4. **Trần của mô phỏng:** thuật toán Python nặng gấp 15 lần đạt 99,83–99,88 %. Khoảng cách còn lại 1,8 lượt / 1000.
5. **Cách "thấy kim chạm xanh thì bấm" (phản xạ) chỉ được 69 %** (vòng 5: 33 %) vì độ trễ máy 30–60 ms, kim vòng 5 đi hết
   6 % thanh trong 45 ms mà vùng xanh chỉ rộng 5–8 % thanh. Đó là lý do bot phải **dự đoán** và bấm **trước**.
6. **Ảnh thật:** tìm đúng thanh/kim/vùng xanh 8/8 ảnh (cả khi xoay ngang, tối 30–45 %), 0/77 ảnh không có thanh bị báo nhầm,
   kim chính xác 0,01–0,02 px, đo 1 khung 0,2 ms. Xem `03_anh/bot_nhin_thay/`.
7. **CHƯA TỪNG CHẠY TRÊN WINDOWS THẬT / ROBLOX THẬT.** Toàn bộ làm trong sandbox Linux, exe biên dịch chéo bằng Zig.
   Mọi số ở trên là mô phỏng + 8 ảnh thật. Phải nói rõ điều này với người dùng.
8. **Việc còn lại có ý nghĩa:** chạy trên máy thật, gửi `FishFight_log.txt`, sửa theo dữ liệu thật (§8). Tinh chỉnh thêm
   trên mô phỏng là vô ích — đã thử và ghi lại đầy đủ (§7).
9. **Trên mạng không ai đạt 100 % bằng cách đọc màn hình.** Chỉ có script executor (bơm Lua vào client Roblox, "Auto
   Perfect") là 100 %, nhưng đó là hack client, mất tiền và có thể bị ban. Macro pixel/AHK không công bố số; bot theo dõi
   tốt nhất công bố 96 % cho minigame dễ hơn (§9).
10. **Luật người dùng đặt ra** (phải giữ): 1 file exe, không cài đặt, bot **tự bấm** (không làm kiểu "máy báo nhịp, người
    bấm" — đã bị từ chối), trả lời tiếng Việt dễ hiểu, không hỏi vặt, không tune mô phỏng thêm, bench giữ khoá.

---

## 1. Thư mục này có gì

| Thư mục / file | Là gì | Dùng khi nào |
|---|---|---|
| `00_DOC_NAY_TRUOC.md` | File này | Đọc đầu tiên |
| `01_bot/FishFight_Bot_v3.exe` | **Sản phẩm cuối** (79 360 byte, sha256 `f2a95006…fef9`) | Đưa cho người dùng chạy |
| `01_bot/HUONG_DAN_DUNG.md` | Hướng dẫn dùng + bảng số (bản README gốc) | Người dùng đọc |
| `01_bot/SHA256SUMS_v3.txt` | Checksum exe + nguồn | Kiểm tra file không bị sửa |
| `02_code_v3/fishfight.c` | **Toàn bộ mã nguồn** (1 file C, 1135 dòng): lõi thị giác + dự đoán + harness Linux (`-DFF_TEST`) + phần Windows tự bấm | Sửa / build lại |
| `02_code_v3/DESIGN.md` | Thiết kế, bảng A/B, kết quả âm tính, giới hạn (tiếng Việt) | Hiểu vì sao làm thế |
| `02_code_v3/run_all.py` | Kiểm tra đầu-cuối 12 bước (build, an toàn, ảnh thật, mô phỏng, hash bench) | Sau mỗi lần sửa code |
| `02_code_v3/ab_bench.py`, `miss_table.py` | A/B trên mô phỏng khoá; bảng trượt theo (chế độ, vòng) | So sánh phiên bản |
| `02_code_v3/real_images_check.py`, `subpixel_test.py` | Cổng ảnh thật; độ chính xác dưới pixel | Khi sửa phần thị giác |
| `02_code_v3/fishfight_cue_BI_LOAI.c`, `human_cue_sim.py` | Biến thể "máy báo nhịp, người bấm" — **ĐÃ BỊ TỪ CHỐI**, giữ làm lịch sử | Đừng dùng lại |
| `02_code_v3/fishbot_v3_release.tar.gz` | Gói v3 nguyên bản (src/tests/tools/logs) như đã giao trên Drive | Giải nén để có đúng cây thư mục |
| `03_anh/anh_goc/` | 8 ảnh thật của game (wiki, YouTube thumbnail, bài viết) — dữ liệu chuẩn duy nhất | Xem game trông thế nào |
| `03_anh/bot_nhin_thay/` + `tong_hop_bot_nhin_thay.png` | 8 ảnh trên, vẽ đè thứ bot đo được (khung thanh, vùng xanh, kim) — số lấy thẳng từ harness C | Kiểm tra mắt bot |
| `03_anh/demo_mo_phong_1_tran.mp4` | Video 13 s: lõi C thật chơi 1 trận 5 vòng trong **mô phỏng** (game 60 fps, trễ máy 40 ms, bot không được biết trễ) | Hiểu bot làm gì theo thời gian |
| `03_anh/demo_mo_phong_fps_giat.mp4` | Như trên nhưng fps giật 60↔30, trễ 65 ms | Thấy bot tự học trễ |
| `03_anh/demo_vong1.gif` | 3 s đầu của video 1 (xem nhanh) | |
| `04_log/` | Log thật của mọi con số trong tài liệu này | Đối chiếu |
| `05_bench_python/` | Bench khoá (`physics_sim.py` = mô phỏng vật lý, `real_gt.json` = đáp án 8 ảnh, `BENCH_LOCK.sha256`), bot Python tham chiếu (99,83–99,88 %, chậm 15×), `REPORT.md`/`NOTEBOOK.md` của giai đoạn 1 | Chạy lại A/B, hiểu lịch sử |
| `05_bench_python/fishbot_bench_python_full.tar.gz` | Toàn bộ cây `fishbot/` (bench + 77 ảnh âm + bot Python + tools), 18 MB | Giải nén vào `/home/user/fishbot` để các script chạy đúng đường dẫn |
| `tools/ve_anh.py`, `tools/demo_video.py` | Script tạo ảnh/video trong `03_anh` | Tạo lại khi đổi code |

Các script mặc định dùng đường dẫn `/home/user/fishbot` (bench) và `/home/user/fishbot_v3` (v3); giải nén 2 tarball vào đúng
chỗ đó, hoặc sửa 2 hằng đường dẫn đầu file.

---

## 2. Bot hoạt động thế nào (nói đơn giản)

1. **Chụp màn hình** đúng 1 lần mỗi khung hình màn hình (đồng bộ với DWM qua `DwmFlush`, khung trùng byte thì bỏ). Chỉ chụp
   khi cửa sổ đang ở trước mặt có tên chứa "Roblox"; khung đen (fullscreen độc quyền) thì từ chối, không bấm.
2. **Tìm thanh**: đi tìm dải pixel "có màu" (max(R,G,B) ≥ 90, max−min ≥ 70, B ≤ 0,6·max — ngưỡng tự co giãn theo độ sáng
   khung) có viền tối hai bên, dọc hoặc ngang. Không có thì báo "không thấy" (0/77 ảnh nhiễu bị nhận nhầm).
3. **Đo kim**: trên profile 1 chiều dọc thanh, kim = chỗ lõm tối sâu nhất (độ sâu tương đối ≥ 0,35), tâm tính theo trọng số độ
   tối → chính xác 0,02 px. **Vùng xanh** = đoạn G > B + 10 và (R−B)/(G−B) ≤ 0,5, mép nội suy 0,5.
4. **Dự đoán**: kim chạy kiểu bóng bàn (tam giác). "Trải phẳng" quỹ đạo (billiard unfolding) rồi khớp đường thẳng bình phương
   tối thiểu trên ≤ 400 mẫu mới nhất trong 0,5 s; bỏ điểm lệch > max(3·rms, 0,006); nhận fit khi n ≥ 8, kéo dài ≥ 0,12 s,
   |vận tốc| ≥ 0,05 thanh/s, rms ≤ 0,02. Có kiểm tra đổi tốc độ (6 phần dư mới nhất cùng dấu → bắt đầu lại). Từ đó tính
   thời điểm kim đi qua **tâm** vùng xanh.
5. **Bấm trước**: gửi SPACE lúc `t_tâm − τ − lead`. τ = độ trễ máy (chụp + gửi phím + game ghi nhận), lead = bù nửa khung
   hiển thị (`LEAD_K · max(0, chu kỳ bước kim − chu kỳ đọc)`, chu kỳ bước kim = trung bình cắt 8 mẫu).
6. **Học τ**: sau khi bấm, game đóng băng kim ở vị trí nó ghi nhận. Bot đọc vị trí đó, so với vị trí dự đoán → suy ra τ thật
   → lọc Kalman vô hướng (kẹp 5–120 ms) → lưu `FishFight_tau.txt` cạnh exe. Trễ máy đổi +30 ms thì khoảng 3 vòng là về 100 %.
7. **Ghi log** `FishFight_log.txt`: mỗi lượt một dòng
   `Luot N: BAM +0.83s | du doan kim … | vung … | kim dung 0.512 -> TRUNG | lech tam +4 ms | tre 38 ms | tong 3/3`.
   F10 bật/tắt, F12 thoát và in TỔNG KẾT (bấm/trúng, lệch tâm trung vị, fps đo được, ms/khung, RAM).
   `FishFight_Bot_v3.exe dry` = chỉ đo, không bấm.

An toàn: chỉ dùng `SendInput` (phím ảo chuẩn Windows). Không đọc/ghi bộ nhớ Roblox, không hook, không inject — `run_all.py`
có bước quét nguồn cấm các API đó. Có bị anti-cheat soi hay không thì **chưa kiểm chứng** (chưa chạy thật).

---

## 3. Con số (tất cả từ bench khoá, cùng seed; log trong `04_log/`)

### 3.1 Mô phỏng (`physics_sim.py`: game vẽ khung 60 / 120 / giật 60↔30 / không giới hạn; bot đọc 60–240 lần/s; trễ máy 15–80 ms ẩn)

| Phiên bản | Trúng |
|---|---|
| Phản xạ "kim vào xanh thì bấm" (mép / tâm) | 69,2 % / 51,2 % (`reactive_baseline.log`) |
| C# v2 (.bat) | 99,19 % |
| C v2 `FishFight.exe` | 99,44 % |
| **C v3 `FishFight_Bot_v3.exe`** | **99,65 %** = 4783/4800, seeds 1–4 (`miss_table_c_v3_bot.log`); seeds 5–6: 99,54 % |
| Python a82 (tham chiếu, 15× chậm) | 99,83–99,88 % |
| AI khác (gói tar trên Drive) | 99,58 % |

Theo vòng (v3, 5 vòng/trận): v1–v3 100 %, v4 99,7 % (957/960), v5 98,6 % (946/960).
Theo chế độ vẽ của game: 60 fps 99,75 % · 120 fps 99,94 % · không giới hạn 99,85 % · giật 60↔30 98,33 % (v2: 97,12 %).
Tốc độ đọc 30–500 Hz: 99,70 %. Fps đọc tụt một nửa giữa vòng: 99,5 %. Trễ nhảy +30 ms: về 100 % sau ~3 vòng.
17 lượt trượt còn lại: giật-v4 8, giật-v3 3, giật-v1 1, 60fps-v4 5 (chỉ số vòng 0-based → tức vòng 4–5).
Độ rộng vùng xanh quy ra thời gian: ±85–250 ms (v1–3), ±27–55 ms (v4), ±18–35 ms (v5). CPU: 18–40 µs mỗi lần cập nhật.

### 3.2 Ảnh thật (`real_images.log`, `subpixel.log`)

| Biến thể | Đúng |
|---|---|
| Ảnh gốc / xoay ngang / tối 45 % / tối 30 % | 8/8 mỗi loại, sai số kim trung vị 0,01–0,02 px |
| Kim trắng (giả lập theme sáng) | 6/8 (hỏng: `itemlevel_slap.png`, `yt_1sVTcXHxxqU.jpg`) — chấp nhận |
| 77 ảnh không có thanh × 3 biến thể | 0 báo nhầm |
| Thời gian | tìm thanh ≈ 0,8 ms, đo 1 khung 0,21 ms (max 0,42) |

### 3.3 Kiểm tra đầu-cuối: `run_all.py` → 12/12 PASS, 115 s (`run_all.log`). Exe chỉ import GDI32/USER32/WINMM/KERNEL32 (+UCRT),
dwmapi/avrt nạp động; có `SendInput`, không có API inject.

---

## 4. Các file bot tạo ra trên máy người dùng

* `FishFight_tau.txt` — độ trễ đã học (giây). Xoá = học lại từ đầu.
* `FishFight_log.txt` — mỗi lượt một dòng (định dạng ở §2.7). **Đây là thứ cần xin người dùng gửi lại.**

Cách đọc log để chẩn đoán:
* `lech tam` luôn cùng dấu (ví dụ toàn +20 ms) → τ học chưa xong hoặc lead sai → xem `tre` có đang hội tụ không.
* `TRUOT` tập trung vòng 4–5 với `lech tam` tản mát ± → fps giật; bảo người dùng hạ đồ hoạ, đặt Roblox Maximum Frame Rate 240.
* Nhiều lượt không có dòng BAM → không tìm thấy thanh (độ phân giải/giao diện khác) → xin ảnh chụp màn hình gốc, thêm vào
  `03_anh/anh_goc` + đáp án vào `real_gt.json` (nhưng **không** sửa bench đã khoá — tạo bộ mới).

---

## 5. Build và kiểm tra lại

```
# harness Linux (dùng cho mọi test/A-B):
cd fishbot_v3/src && gcc -O2 -Wall -Wextra -Wno-unused-function -DFF_TEST fishfight.c -o /home/user/.cache/fftest3 -lm

# exe Windows (Zig 0.13.0, không cần Windows; tải: https://ziglang.org/download/0.13.0/zig-linux-x86_64-0.13.0.tar.xz):
ZIG_GLOBAL_CACHE_DIR=/home/user/.cache/zigcache ZIG_LOCAL_CACHE_DIR=/home/user/.cache/zigcache \
/home/user/.cache/zig/zig cc -target x86_64-windows-gnu -O2 -s -Wall -Wextra -Wno-unused-function fishfight.c \
  -o /home/user/fishbot_v3/FishFight_Bot_v3.exe -lgdi32 -luser32 -lwinmm -lkernel32

# kiểm tra tất cả (~2 phút, tự build lại harness + exe):
cd /home/user/fishbot_v3 && python3 tests/run_all.py | tee logs/run_all.log
# A/B và bảng trượt:
python3 tools/ab_bench.py c bin=/home/user/.cache/fftest3 grid=g4 seeds=1,2,3,4
python3 tools/miss_table.py c bin=/home/user/.cache/fftest3 seeds=1,2,3,4
# bench còn nguyên không:
cd /home/user/fishbot && python3 bench/hash_lock.py verify      # phải ra OK 350d30c5…59e3
```

Giao thức harness (`fftest3 agent`, stdin/stdout, số in bằng `%.9f` — **không** gửi repr của numpy float, sscanf sẽ hỏng
im lặng): `R` (vòng mới) · `Z lo hi` (vùng xanh) · `U t pos|none` → trả `ts` (−1 = chưa bấm) · `F ts pReg` (phản hồi sau bấm)
· `T` → τ ms · `N` → số lần đổi tốc độ / CA · `S tau_s` · `V 0|1` · `P` · `Q`. `fftest3 vis list.txt` = đo ảnh (xem
`tools/ve_anh.py` để biết định dạng dòng ra).

Cần: Python 3, numpy, opencv-python (chỉ cho test/ảnh), gcc. Người dùng cuối **không** cần gì cả.

---

## 6. Lịch sử phiên bản (ngắn)

| | Nội dung | Kết quả |
|---|---|---|
| Giai đoạn 1 (Python) | `vision.py` v4m + `agent.py` a82 + bench khoá | 99,83–99,88 % mô phỏng, 8/8 ảnh — là **trần tham chiếu** |
| Lite / C# `.bat` | 1 file .bat tự biên dịch C# bằng PowerShell | 99,19 % |
| v2 `FishFight.exe` (C, Zig) | tự bấm, Kalman τ, dedup khung | 99,44 % |
| v3 nhịp (bị loại) | máy báo nhịp cho người bấm | người chơi giả lập 84,6 % → **người dùng từ chối** |
| **v3 `FishFight_Bot_v3.exe`** | thị giác v3 (centroid toàn độ tối, cửa sổ theo thời gian, stepP trung bình cắt, lead nửa khung) + runtime tự bấm của v2 | **99,65 %** |

---

## 7. ĐÃ THỬ VÀ THẤT BẠI — đừng làm lại (chi tiết `02_code_v3/DESIGN.md` §5, log `04_log/ab_v3.log`)

* Cổng tin cậy (chỉ bấm khi P(trúng) ≥ 0,985): 0 lợi ích trên lưới chính, −0,7 % lưới phụ → tắt.
* Lead = ½ chu kỳ đọc luôn bật: tệ hơn. Lead = 1 chu kỳ bước kim luôn bật: 30 Hz sập còn 96 %. Lead chỉ khi "đã phân giải": 99,02 %.
* Median-3 cho chu kỳ bước kim: nhiễu hơn trung bình cắt 8. Viền "vô sắc": +3 báo nhầm. Kim theo giao cắt nửa độ sâu / làm
  mượt Gauss: kém centroid. Kalman với R thay đổi (3 kiểu): không hơn R hằng.
* `useVRound`/gate chỉ có ích cho chân trời 1,3 s của bản nhịp → lõi mặc định tắt.
* Lưới dò tìm tham số thêm nữa = khớp vào mô phỏng (over-fit). Khoảng cách tới trần Python chỉ còn 1,8/1000 và trần đó
  cũng chỉ là trần của **mô phỏng**, không phải của game thật.
* Lỗi đã sửa, đừng tái phạm: poll 1000 Hz không dedup làm sập fit (61 %) → đã dedup + DwmFlush, **không** sửa bằng cách tăng
  NMAX; `if (getenv("LEAD"))` làm LEAD=0 ≡ LEAD=1 → dùng atoi; các so sánh lead on/off trước mốc "robust-stepP" trong
  `ab_v3.log` không hợp lệ.
* Dữ liệu: Fandom HTML 403 (dùng `api.php` + CDN static.wikia với UA trình duyệt); tải video YouTube bị chặn — đừng thử lại.
* Cách làm việc bị người dùng phê bình (đừng lặp): liệt kê pip packages, deliverable phình to, CLI nhiều bước, dừng giữa
  chừng để hỏi/giải thích, tiếp tục tune sau khi đã bảo dừng, báo cáo đầy thuật ngữ.

---

## 8. VIỆC TIẾP THEO CÓ GIÁ TRỊ (theo thứ tự)

1. **Chạy thật** trên Windows: `FishFight_Bot_v3.exe dry` 1–2 trận → kiểm tra có dòng "thấy thanh", fps đo được, ms/khung.
   Rồi chạy thật ≥ 3 trận, lấy `FishFight_log.txt` + `FishFight_tau.txt`.
2. Từ log: τ hội tụ về bao nhiêu, `lech tam` phân bố thế nào theo vòng, trượt rơi vào vòng nào. Chỉ sửa cái log chỉ ra.
3. Rủi ro thật chưa biết: DPI scaling ≠ 100 %, nhiều màn hình, Roblox fullscreen độc quyền (ảnh đen → bot báo), theme/shader
   mới của game, kim sáng màu (2/8 ảnh hỏng), focus phím (SendInput chỉ tới cửa sổ đang active), anti-cheat.
4. Cài đặt máy giúp nhiều hơn mọi tinh chỉnh thuật toán: Roblox → Esc → Settings → **Maximum Frame Rate = 240** (có sẵn từ
   5/2024), hạ đồ hoạ để fps **không giật** (Shift+F5 xem fps), cửa sổ/borderless, đóng app nặng GPU.
5. Nếu có ảnh/video thật từ máy người dùng: tạo bộ ảnh mới (không đụng bench khoá), chạy `real_images_check.py` kiểu mới,
   đo lại.

---

## 9. Đã tra trên mạng (29/12/2026) — có ai đạt 100 % không?

| Loại | Cách | Độ chính xác | Giá |
|---|---|---|---|
| Script executor (Delta/KRNL/…): "Auto Perfect", "Instant Catch", "Always Perfect Catch" | bơm Lua vào client, gọi thẳng hàm game, bỏ qua minigame | 100 % | 6–8 $/tuần, key; vi phạm ToS, có thể ban |
| Macro pixel (AHK/Python): thấy màu ở toạ độ thì bấm | phản xạ | không công bố; theo bench này ≈ 69 % | toạ độ cứng theo độ phân giải |
| Bot theo dõi + ngoại suy (PD controller) cho minigame kiểu Fisch "giữ thanh dưới cá" | dự đoán | 96 % / 130 lượt (số công bố tốt nhất tìm được) | minigame khác, dễ hơn kiểu bấm-một-phát |

Kết luận: ngoài hack client, không có gì công khai vượt kiểu dự đoán + học trễ mà bot này đang làm. Bot này **không** làm
kiểu executor và không nên — người dùng đã được giải thích.

---

## 10. Vị trí trên Google Drive (ID file)

* Thư mục bàn giao này trên Drive: `FishFight_BAN_GIAO` id `1Eq5yZoC3q04-WGu1AqbRd2mkYPOg8Enx`
  (https://drive.google.com/drive/folders/1Eq5yZoC3q04-WGu1AqbRd2mkYPOg8Enx) — cùng cấu trúc thư mục như bản này.
* `FishFight_Bot_v3.exe` bản gốc: id `1bhW-mitkqdGPdNDKHlDDFtQhnwt7-TJ8` (md5 `da8762414ff3f9e372a50c561f4366cf`).
* `fishbot_v3_release.tar.gz`: id `1Brmlv5eYnSVUYi0VvKWGHBepnWOlmwYV`.
* Cũ: v2 `FishFight.exe` id `12CrKhdjQg5OLi_zfLeaxeNDPDRn00WOs`; `README_FishFight_exe.txt` id `1b8q88cuDUFfvkx_zL3J2woYFwAeMDKe3`;
  `FishFight_Final.bat` (C#) id `1jByckRW0-00X9iFl9qWGqxlGk_6UTQr2`; `FishFight_Meter_v3.exe` id `1hMbGnOYS1SKXa0Pg0ofU_6JLgk8U3NDr`
  = **bản nhịp bị loại, đừng dùng**; gói của AI khác id `1dLQw7o5NYywrPks8RGe3ONczRS9DUPQc`; bot cũ của người dùng
  `BotTatCa_v49.bat` id `12tFi-qyRn9guy5hS0gELWY0_hxTKGfZe`.

Checksum của mọi file trong thư mục này: `SHA256SUMS_BAN_GIAO.txt`.

- **06_CAU_LENH_CHO_AI_MOI.md** (gốc thư mục): câu lệnh soạn sẵn để giao cho AI khác tối ưu tiếp trong một lần chạy (Khối A chính, Khối B tiếp tục, Khối C kiểm tra ở chat mới). Drive id 1XNm0HVqJB-flJGtJM0DEtAuyOccIyRnF.
