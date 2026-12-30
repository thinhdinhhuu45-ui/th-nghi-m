# TRẠNG THÁI FishFight v6 — bằng chứng hiện tại

Cập nhật theo các log trong repo, không suy diễn từ log partial. Branch làm việc:
`arena/d5d05cf1-th-nghi-m`. Đây là checkpoint làm việc, **không phải bàn giao v6**.

## Bench và hai tham chiếu Python

- Bench khóa: 93 file, root SHA `350d30c5435b3c5f81b1735af8cccba8196a68ba7dbfbe14598ffaa7796a59e3`; `hash_lock.py verify` vẫn OK sau các chạy.
- `logs_v6/recovered_bench_smoke_repo_venv.log`: smoke bằng `fishfight_work/.venv` → ALL PASS; G1 8/8, 0/77 FP; hash unchanged. Venv này được tạo từ `requirements.txt`, không phụ thuộc `/tmp/fishbot-venv`.
- `agent_locked.py` SHA `9f97f4e4042015b681e521d8e27a147489502457cab52f28cdf55bf838d2e894`.
- `agent_a82_drive.py` SHA `ed089c2a55425ed348ffe67719f8222ddf53e193a3b2539c3b6bff2b9541397b`.
- Hai bản Python được giữ riêng; không trộn thuật toán hoặc ghi đè một bản bằng bản kia.
- Smoke bench Python: ALL PASS. G1 hiện tại: 8/8 ảnh dương, 0/77 ảnh âm. G2 hiện tại: **171/200 = 85,50%, FAIL**; không nới ngưỡng.

## Kết quả Python đã hoàn tất

- `logs_v6/locked_g4.json`: 4800 vòng, 4794 hit, no_press=0, oracle=4800; CPU/update 771,774 µs.
- `logs_v6/a82_drive_g4.json`: 4800 vòng, 4793 hit, no_press=0, oracle=4800; CPU/update 759,035 µs.
- `logs_v6/locked_g3b_seed1.json`: 200 trial dev seed 1; `rounds_to_98pct=null`, recovery mean/p98=3,37/15,0 vòng. Không đạt tiêu chí ≤5 vòng.
- `logs_v6/a82_g3b_seed1.json`: 200 trial dev seed 1; `rounds_to_98pct=12`, recovery mean/p98=3,875/14,02 vòng. Không đạt tiêu chí ≤5 vòng.
- Các kết quả này là dev seed 1, chưa phải gate all-seed và chưa chứng minh Windows/Roblox thật.

## Port C locked — chỉ lõi timing, chưa phải exe v6

- Source: `v6/src/agent_locked_port.c`; binary harness Linux: `v6/build/fftest_locked_port` (build output không commit).
- Source SHA hiện tại: `0439d2fa67ce470a456a7174cf2ba3ecf3dd6e32e0a5d5170b03f95abc121f30`; binary harness Linux hiện tại: `008a85b9df7eab8aaf7587c4f638848a9cad1def63c8f52869b2b835930da5a7`.
- Source/binary trước cache (lịch sử): `a922e74126b8e491bc81698a469380b9de35cdda3e3b16adc45c32a6d6119aa1` / `a785dab119078e2a47882948eba9cfce5c3229ed661424462034a938daa44f96`.
- Build `gcc -O2 -Wall -Wextra -DFF_TEST ... -lm`: exit 0, không warning.
- Parity replay dùng cùng recording Python→C, có match command `M`; bản cache (`logs_v6/parity_locked_port_{g4,sub,fps}_cache.json`) đạt:
  - g4, 2 match/cell: 32.008/32.008 update, 240/240 round exact.
  - sub, 2 match/cell: 34.092/34.092 update, 200/200 round exact.
  - fps, 2 match/cell: 20.173/20.173 update, 140/140 round exact.
  - Tổng: **86.273/86.273 update, 580/580 round exact**, bench unchanged.
  - Bản tiền cache cũng từng đạt cùng tổng trên log `parity_locked_port_*_final.json`.
- `logs_v6/locked_port_g3b_seed1.json` (tiền cache): C port tái hiện đúng 15 giá trị hit-after-shift và tau-error của locked Python; `rounds_to_98pct=null`, gate FAIL; wall 157,889 s; bench unchanged. Pass của C v5 không được dùng để che kết quả này.
- `logs_v6/locked_port_g3b_cache.json` (bản cache): cùng 15 giá trị hit-after-shift và tau-error; `rounds_to_98pct=null`, gate FAIL; wall 177,482 s; bench unchanged. Đây là dev seed 1, không phải gate all-seed.
- `logs_v6/locked_port_g4_seed1.json` (tiền cache, lần chạy cũ): 24 cell, 10 match/seed 1; **1199/1200 hit = 99,9167%**, no_press=0, oracle=1200/1200; CPU/IPC 111,036 µs/update; wall 724,546 s; bench unchanged. Một miss ở R=120/tau=50; đây là seed 1, chưa phải toàn bộ seeds 1–4.
- `logs_v6/locked_port_g4_cache.json` (bản cache): cùng **1199/1200**, no_press=0, oracle=1200/1200; CPU/IPC 101,114 µs/update; wall 17,076 s; bench unchanged. Wall này không so sánh trực tiếp với lần 724 s cũ vì có sự khác biệt tải/môi trường.
- Control biên dịch lại từ source tiền cache `a922e741…` (binary control `77f218710a68ff351aa05749e38f6683bb7557796ec04ba388f5c2a7823d860c`, không đồng nhất binary `a785…` cũ): `logs_v6/locked_port_g4_precache_control.json` đạt 1199/1200, CPU/IPC 107,144 µs/update, wall 18,084 s; `logs_v6/native_precache_vs_cache_g4.json` cho **150.931/150.931 update và 1.200/1.200 round exact** giữa binary control và cache trên cùng recording. Cache chỉ là tối ưu tương đương đã kiểm, không phải thay đổi thuật toán.
- ASan/UBSan replay cell đầu tiên không báo lỗi; đây là smoke lịch sử, không phải proof toàn bộ hoặc của binary cache.

## C v5 và Windows — tách biệt

- C v5 native g4 cũ: 4800 vòng, 4783 hit; native G3b dev seed 1 pass với `rounds_to_98pct=3`. Đây là kết quả của C v5, không phải C locked port/v6.
- `v6/build/FishFight_Bot_v5_rebuilt.exe` chỉ là build bổ trợ từ source v5; chưa chạy Windows/Roblox thật và không phải hai exe v6.

## Việc chưa đạt / rào cản

- Chưa có robust vision v6, C1–C5 max, hai build `FishFight_Bot_v6_MAX.exe` và `FishFight_Bot_v6.exe`, hoặc bằng chứng Windows/Roblox thật.
- Chưa có hai bản từ cùng source với một phím bật/tắt dùng chung và một phím đóng; không thêm nút/menu/cấu hình.
- Chưa có measurement/validity holdout/ceiling proof cho MAX và side-by-side MAX/thực dụng; chưa ghi dòng chọn build vì chưa có hai build hợp lệ.
- Lượt nghiên cứu đa ngôn ngữ/một lần đã được ghi trong `v6/NGHIEN_CUU.md` và `research/search_log.json`; source/metadata tại `research/candidates/`. Chưa có ứng viên ngoài locked agent nào được bench và đưa vào code; không mở giai đoạn nghiên cứu thứ hai.
- Không còn tiến trình native g4/G3b đang chạy khi ghi checkpoint này; các log nêu trên là kết quả đã kết thúc.

## Quy tắc checkpoint

Source, harness, test, recording, log và trạng thái phải nằm trong repo và được commit. Checkpoint nén sẽ được upload vào Drive `07_v6/_checkpoint` của dự án `FishFight_BAN_GIAO`; mỗi mốc cập nhật trạng thái, commit và ghi đè checkpoint. Binary build và cache vẫn được ignore; source và bằng chứng là nguồn sự thật.
