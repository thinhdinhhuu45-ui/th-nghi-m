# BÁO CÁO FishFight v6 — bản THỰC DỤNG

Nhánh: `arena/d5d05cf1-th-nghi-m`. Đây là bản bàn giao thực dụng, không tiếp tục tối ưu MAX/chạm trần. Không chạy holdout mới, không nghiên cứu mạng thêm và không sửa bench/test cũ.

## 1. File bàn giao

- `FishFight_Bot_v6.exe`: bản chính, Windows x86_64 PE, 668160 byte.
- `FishFight_Bot_v6_MAX.exe`: bản phụ cùng source, chỉ kèm vì đã qua cùng kiểm tra static; không phải chứng minh MAX/ceiling.
- `THU_KHONG_BAM_v6.bat`: chạy thử không gửi phím.
- `SHA256SUMS_v6.txt`: hash của file bàn giao và source/evidence chính.
- `DOC_TRUOC_v6.md`: hướng dẫn 13 dòng cho người không lập trình.

Không cần cấu hình hoặc cài thêm phần mềm để dùng exe. F10 bật/tắt, F12 đóng. Thêm argument `dry` để chỉ đo/log và không gọi `SendInput`.

## 2. Đối chiếu chuẩn 1–5

### 1) EXE và an toàn

- Đã build cả hai PE bằng Zig 0.17.1; bản chính SHA-256 `e4da557d2d7d3869efa43c29805fdd7f6d41e1fe0b0a2f50f97a06887716f0ee`.
- Source có F10/F12, GDI screen capture và `SendInput`; không có `keybd_event`, `mouse_event`, hook, inject, `OpenProcess`, `ReadProcessMemory`, `WriteProcessMemory` hoặc memory-info API.
- `final_static_audit.json`: cả hai PE có đúng một import `SendInput`, không forbidden import; bản root khớp bản build.
- Ảnh máy thật 1920×1200 original và crop đều đạt `2/2`; GT ghi rõ kim che mép trên vùng xanh và cờ `est/ok`, nên ca che này không bị báo nhầm.
- **Chưa kiểm chứng runtime:** chưa chạy exe trên Windows/Roblox thật, nên chưa thể khẳng định focus, UIPI, capture thật, phím thật hoặc độ ổn định khi thanh bị che trong gameplay.

### 2) Bench gốc nguyên bản — G4

Chạy bằng `bench/physics_sim.py` nguyên bản, native `agent_api_test` (wrapper production), seeds development `1,2,3,4`, 10 match/cell:

- **4794/4800 = 99,875%**, lớn hơn mức yêu cầu 99,65%.
- `no_press=0`, `presses=4800`, `oracle=4800/4800`.
- Bench lock trước/sau đều `350d30c5435b3c5f81b1735af8cccba8196a68ba7dbfbe14598ffaa7796a59e3`.
- Cross-check với `fftest_locked_port`: cũng `4794/4800`.
- Log: `logs_v6/final_api_g4_original.json` và `final_g4_original.json`.

Đây là development simulation, không phải holdout và không phải kết quả chơi Roblox thật.

### 3) Bộ tốc độ video — chạy script nguyên bản

Script `v6/tools/video_speed_bench.py` là bản sao nguyên vẹn từ Drive `10_video_that/trace_va_tool.tar.gz` (SHA-256 `ac4385c731d794f676725ca7688f8f18ff2edd357f334fad0c872d3eb3bb0e74`). Bench không bị sửa; chỉ monkeypatch `MatchParams.v0` trong process như script gốc.

Kết quả fresh trên seeds `1,2`, 2400 vòng/dải:

| Dải v0 | v6, wrapper có match reset | v3R2 fresh | Kết luận |
|---|---:|---:|---|
| 0,55–1,0 bar/s | 2396/2400 = 99,83%; no-press 0 | 2386/2400 = 99,42%; no-press 0 | v6 cao hơn |
| 1,0–1,5 bar/s | 2375/2400 = 98,96%; no-press 0 | 2348/2400 = 97,83%; no-press 0 | v6 cao hơn |
| 1,4–2,0 bar/s | 2308/2400 = 96,17%; no-press 0 | 2304/2400 = 96,00%; no-press 7 | v6 cao hơn |

Lưu ý protocol bắt buộc: proxy C# cũ để trống `start_match()`, trong khi `V6Agent` production gọi match reset. Với v6 đã thêm test-only `v6/tools/cs_agent_proxy_match.py` chỉ gửi lệnh `M` hiện có; script và bench vẫn nguyên bản. Nếu chạy v6 với proxy cũ không gửi `M`, kết quả là control `2392/2400`, video `2309/2400` (36 no-press), stress `2259/2400`; hai dải sau thấp hơn v3R2 và **không được coi là kết quả production-equivalent**. Logs cả hai cách đều được giữ để không che khuyết điểm này.

### 4) Vision và sanitizer

Cả `vision_v6_test` và `vision_v6_test_api` trên cùng 181 ảnh:

- G1: **8/8** ảnh dương.
- Ảnh âm: **0/77** false positive.
- G2 bổ sung: `87/96` (90,625%), chỉ ghi số đo, không nới ngưỡng.
- Máy thật original/crop: **2/2 cho từng binary**.
- ASan + UBSan + LeakSanitizer trên đủ 181 ảnh: exit `0`; log không có AddressSanitizer, LeakSanitizer hoặc runtime error.
- Bench lock unchanged sau mọi chạy.

### 5) C3/C5 — số đo và giới hạn

Đây là số đo native Linux, không suy ra số đo Windows:

| Phép đo | Số đo |
|---|---:|
| Vision standard, 181 ảnh, tổng find | mean 40,953 ms; median 36,752 ms; p95 104,510 ms; max 214,591 ms |
| Vision API, 181 ảnh, tổng find | mean 41,572 ms; median 37,880 ms; p95 107,574 ms; max 217,249 ms |
| G4 API native agent qua IPC | 122,091 µs/update; wall 83,875 s cho 4800 vòng |
| G4 locked native qua IPC | 126,070 µs/update; wall 86,638 s cho 4800 vòng |

CPU nêu trên gồm IPC, không phải CPU thuần của C. Harness hiện tại không tách riêng tìm thanh và đo kim. Source exe đã có thống kê capture/detect/process/input/lock, CPU ms và bộ đếm `WAKE(Sleep/timer)`; **chưa có số ms thật cho capture/input/lock, CPU%, số lần thức dậy hoặc hao pin trên Windows vì chưa chạy Windows/Roblox**. Không điền số 0 giả.

## 3. Cách tái lập

Từ `fishfight_work` trong repo:

```bash
python3 -m venv .venv
.venv/bin/python -m pip install ziglang==0.17.1 numpy==2.4.6 opencv-python-headless==5.1.0.95
PYTHON=$PWD/.venv/bin/python v6/build_v6.sh
.venv/bin/python recovered_bench/fishbot/bench/hash_lock.py verify
```

G4 production wrapper:

```bash
.venv/bin/python v6/tools/evaluate_agent.py \
  --native-binary v6/build/agent_api_test --native-match --grid g4 \
  --seeds 1,2,3,4 --out logs_v6/final_api_g4_original.json
```

Vision và máy thật:

```bash
.venv/bin/python v6/tools/native_vision_eval.py --binary v6/build/vision_v6_test \
  --mode both --per-image 12 --seed 20261229 --out logs_v6/final_native_vision_standard.json
.venv/bin/python v6/tools/machine_real_eval.py --binary v6/build/vision_v6_test \
  --out logs_v6/final_machine_real_standard.json
```

Sanitizer (sau khi driver vision tạo `runs/v6_native_vision/list.txt`):

```bash
gcc -std=gnu99 -O1 -g -fsanitize=address,undefined -fno-omit-frame-pointer \
  -Wno-unused-function v6/src/vision_v6_test.c -o /tmp/vision_v6_test_san_final -lm
ASAN_OPTIONS=detect_leaks=1:halt_on_error=1 \
  /tmp/vision_v6_test_san_final vis runs/v6_native_vision/list.txt
```

Static audit:

```bash
.venv/bin/python v6/tools/final_static_audit.py
```

Với speed test, dùng script gốc trong `v6/tools/video_speed_bench.py`; tham chiếu v3R2 fresh nằm ở `logs_v6/final_v3r2_video_speed_*.log`. Để tái lập cách chạy v6 có match reset, tạo một wrapper `/home/user/fishbot` có `bench` symlink tới bench khóa và `tools/dev/cs_agent_proxy.py` symlink tới `v6/tools/cs_agent_proxy_match.py`, rồi gọi script với `bin=$PWD/v6/build/fftest_locked_port`, `seeds=1,2` và ba dải `v0=0.55,1.0`, `1.0,1.5`, `1.4,2.0`. Với v3R2, dùng proxy gốc và binary `/tmp/fftest_v3R2_final` được build từ `v6/data/v3r2/fishfight_v3R2.c` (bản sao nguyên vẹn của source Drive).

## 4. Chưa kiểm chứng / không tuyên bố

- Chưa chạy Windows/Roblox thật; chưa có bằng chứng runtime, anti-cheat/UIPI, focus, fps thật, latency thật hoặc pin thật.
- Không chạy holdout seeds `5–6` hoặc base seed `424242`, theo yêu cầu dừng; không có holdout/ceiling/MAX proof.
- Ảnh máy thật chỉ là một khung hình original và một crop, không phải video chơi thật.
- Kết quả speed v6 phụ thuộc adapter match reset nêu trên; kết quả proxy cũ thấp hơn đã ghi rõ ở mục 3.
- Đây là bản thực dụng tốt nhất hiện có, không tuyên bố hoàn hảo hay vượt mọi tiêu chí runtime.
