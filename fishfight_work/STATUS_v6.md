# TRẠNG THÁI FishFight v6 — bằng chứng hiện tại

Cập nhật theo các log trong repo, không suy diễn từ log partial. Branch làm việc:
`arena/d5d05cf1-th-nghi-m`. Các mốc dưới đây là lịch sử checkpoint; bản bàn giao thực dụng cuối xem `BAO_CAO_v6.md`.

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

## Mốc vision/photocal parity — 2026-12-29 UTC

- `photocal_v6.c`: nearest-valid-bin fill giờ dùng `count[q] > 0` (các bin gốc), không dùng bin vừa được fill; `p80max`/`p20min` đã cấp phát theo `n` và được giải phóng. Probe trên cùng đầu vào Python cho `97`/`115`: feature max diff lần lượt `0` và `5.96e-08`; prediction khớp tới sai số float.
- Full native tenth: G1 `8/8`, FP `0/77`, G2 `87/96 = 90.625%`; bench unchanged. 181/181 dòng khớp trạng thái/found với `python_reference_fixed_seed.json`. Bar coordinates exact; remaining numeric differences are small float/interpolation residuals, not a claim of exact numerical parity.
- Mask comparison trên 181 ảnh: `0` different mask pixels, `0` different images.
- Native locked timing port G4 tất cả seeds 1–4: `4794/4800` hit, `0` no-press, oracle `4800/4800`; 96/96 cell totals khớp Python `locked_g4.json`; bench unchanged. Đây là kết quả simulation, chưa phải bằng chứng chơi thật.
- Đã thêm `v6/src/v6_api.h`, wrapper detector/agent và `v6/src/fishfight_v6.c`; `v6/build_v6.sh` build hai PE từ cùng source: `FishFight_Bot_v6_MAX.exe` và `FishFight_Bot_v6.exe`. Build Windows bằng Zig thành công; đây là bằng chứng biên dịch, chưa phải chạy Windows/Roblox.
- Native locked timing port: G4 tất cả seeds 1–4 `4794/4800` (96/96 cell khớp Python); sub `1595/1600` (80/80 cell khớp Python); fps `1677/1680` (56/56 cell khớp Python); bench unchanged. Full-grid seed 1 đang chạy, chưa có kết quả cuối ở mốc này.
- Chưa có Windows/Roblox runtime proof, holdout/ceiling proof hoặc báo cáo MAX. Không coi hai PE vừa build là đã đạt C1–C5.

## Mốc latency-reset dev — 2026-12-30 UTC

- Full-grid native locked seed `20261229` đã kết thúc: `44024/44100` hit, `0` no-press, oracle `44100/44100`, CPU/IPC `65,314346 µs/update`, wall `600,016653 s`; bench unchanged. Đây là simulation, không phải real play.
- `diagnose_oracle_gap.py` trên G4 seeds 1–4: locked `4794/4800`, oracle `4800/4800`, đúng `6` round miss; miss theo mode `60=4`, `drops=2`, theo round `r3=2`, `r4=4`; không có no-press. Log: `logs_v6/locked_oracle_gap_g4_seeds1-4.json`.
- Đã so sánh `agent_a82_drive.py` với `agent_locked.py`: A82 đổi latency re-lock và dùng raw `t` thay `t_rel`; không sửa hai reference. Port A82-like trên C tái hiện kết quả G3b seed 1 của Python A82 nhưng vẫn fail gate.
- Chính sách reset có xác nhận (`agent_reset_port.c`, tương đương experimental mode 6): residual centre `>12 ms` mở candidate; cần hai candidate giao nhau và centre cách nhau `<8 ms` mới thay posterior. Trên dev seeds 1–4, G3b `rounds_to_98pct` lần lượt `3,4,5,5` (đều pass ≤5); G4 `4793/4800`, sub `1594/1600`, fps `1677/1680`, no-press `0`; bench unchanged. Đây là kết quả dev, chưa phải holdout/MAX.
- Các chính sách strict immediate reset (mode 2/11) đạt G4 `4793/4800` nhưng G3b seed 2 chỉ `rounds_to_98pct=10`, nên không chọn. Mode 4 immediate centre reset có G3b tốt nhưng G4 chỉ `4781–4789/4800`; không hy sinh C1 để lấy convergence.
- `DEV_HOLDOUT.md` đã cố định: dev seeds 1–4; holdout seeds 5–6 chưa dùng; full-grid holdout base seed `424242` chưa dùng. Không chạy holdout trước khi chốt policy.
- Source sạch `agent_reset_port.c` và harness `fftest_reset` đã được biên dịch; việc so sánh binary sạch với experimental mode 6 đang chạy, chưa ghi nhận là parity đã xác nhận.
- Chưa có Windows/Roblox runtime proof, holdout/ceiling proof, hai build đạt MAX hoặc `BAO_CAO_v6.md` cuối.

## Planner lead diagnostic — 2026-12-30 UTC

- Added read-only diagnostic harnesses `tools/trace_planner_native.py` and `tools/trace_cell_ground_truth.py`; the frozen bench is unchanged. A ground-truth replay of seed 1, R=60, tau=15 ms reproduced the m6_012_008 miss at match 2/round 4: the registered frame was 4.891265 s with position `0.830408`, just below zone `[0.839590,0.899679]`; the preceding frame at 4.857866 s was inside the zone.
- The trace showed the planner could choose the zero-lead candidate when two lead candidates were evaluated. At that press the latency estimate was 13.639 ms versus actual 15 ms, and the arrival crossed the frame boundary. This is a simulation diagnosis, not a real-play claim.
- Experimental `FF_LEAD_MODE=5` disables the zero-lead alternative while retaining the existing lead; mode 6 additionally centers the lead at `P/2`. On one diagnostic cell both variants changed the result from `49/50` to `50/50`, with bench unchanged. Full development results rejected the hypothesis: G4 seeds 1–4 were `4785/4800` for both (baseline m6_012_010 `4793/4800`), and G3b seed 1 was `rounds_to_98pct=4`, mean/p98 `0.635/4.0` (baseline seed 1 `2`, `0.91/7.02`). Do not select lead-only variants; the single-cell improvement was not reproducible as a grid gain.
- The diagnostic replay also showed that changing press timing changes subsequent simulator random draws. Cross-variant miss rows after the first divergence are not paired scenarios; only full original-bench results are used for selection.

## Resolved-lock candidate and real-image acceptance — 2026-12-30 UTC

- `FF_REQUIRE_RESOLVED_LOCK=1` with experimental latency mode 6 (12 ms residual, 10 ms candidate-center window) is a new development candidate. Original-bench G4 seeds 1–4: `4795/4800`, no-press `0`, oracle `4800`, bench unchanged; this is better than locked `4794/4800` and m6_012_010 `4793/4800` on the same development grid, but is not a MAX/holdout claim.
- Same candidate G3b seeds 1–4: `rounds_to_98pct=4,4,5,3`, all pass; recovery mean/p98 respectively `0.94/7.04`, `0.785/4.02`, `1.005/8.04`, `0.75/6.02`. Sub `1594/1600`, fps `1674/1680`; both are worse than locked `1595/1600`, `1677/1680`, so this candidate is rejected despite G4 `4795/4800`.
- Control `locked + require resolved` failed G3b seed 1 (`rounds_to_98pct=10`) and G4 was `4790/4800`; do not use it. Conservative m6 thresholds 20/24/28 ms had G4 `4791`, `4793`, `4793` respectively, so they did not beat the resolved candidate.
- Added `tools/paired_eval.py` and `tools/paired_two_eval.py` as new diagnostics only. They use agent-independent random streams to compare policies without random-draw divergence; they are not replacements for the frozen bench or holdout evidence.
- Real-machine images supplied in Drive `08_anh_may_that` were copied into `v6/data/machine_real/`. `machine_real_eval.py` passed original and crop images `2/2` with the supplied `est` occlusion flag; bench unchanged. This is additional one-frame vision evidence only, not real-play or Windows/Roblox proof.

## Timing candidates after the resolved-lock run — 2026-12-30 UTC

- Original-bench G4: locked `4794/4800`, m6_012_010 `4793/4800`, require-resolved `4795/4800`; require-resolved is rejected on sub/fps as above. `FF_MIN_SPAN=0.35` was worse (`locked 4781`, `m6 4778`, `resolved 4788`). Ambiguous-feedback and tau-clamp variants each remained `4793/4800`.
- Paired G4 (new independent-stream diagnostic, not selection evidence): locked `4792`, m6 `4798`, require-resolved `4796`; all misses were in drops/round 4. `FF_RELOCK_CONFIRM=3` and `FF_STRICT_NARROW=1` each reached `4799/4800` paired, but original G4 was `4791` and `4794` respectively. The combined variant was `4791` original and is rejected.
- `FF_STRICT_NARROW=1` means using the open planner only when the frame clock is unresolved and `v>1.3`, zone half-width `<0.04`. Its G3b seeds 1–4 all pass: `rounds_to_98pct=3,4,5,5`; recovery mean/p98 `0.81/6.0`, `0.925/6.04`, `0.965/9.0`, `0.865/6.0`.
- A fresh same-source A/B was run with `fftest_m6base_current_default` and `fftest_m6base_current_strict` (SHA-identical to `default_new2` and `strictnarrow`, respectively). Original G4 was default `4793/4800`, strict `4794/4800`; sub was default `1594/1600`, strict `1593/1600`; fps was `1677/1680` for both. Paired G4 was default `4798/4800`, strict `4799/4800`, counts `a_only=0`, `b_only=1`, `both=4798`, `neither=1`; all had no-press `0`, oracle `4800`, bench unchanged. Strict is not selected: it loses one sub round versus its same-source default and remains below locked `1595/1600`. Full-grid and holdout were not run for it.
- Paired-harness audit: original `run_cell` uses one `random.Random(seed)` for match/scenario, zone, capture, observation, press and feedback, so different press times can change later draws. `paired_two_eval.py` instead uses named deterministic streams and precomputes identical captures/observations for both agents; each policy gets the same press/feedback stream. It is a valid new diagnostic, not an exact original-bench replay or holdout evidence. The first planner divergence in the original ground trace was strict type `3` versus default type `1` at `v=1.625587`, zone half-width `0.031357`, match 2/round 4; later original-stream rows are not paired and were not used for selection.
- `fftest_experiment_m6_012_010` and older `*_trace` binaries are snapshots and do not contain the full current diagnostic protocol. A trace attempt with the old binary hung waiting for `D/X/Y`; it was stopped. Do not compare its later trace rows with new binaries as a policy A/B. Fresh same-source binaries were used for the decisive A/B above.
- `FF_PERSIST_DTCAP=1` produced identical paired outcomes to the then-current m6 baseline; early-span/need variants did not improve paired totals. Frame-uncertainty jobs were stopped without final JSON and are not evidence.
- No holdout, ceiling proof, Windows/Roblox runtime proof, or final MAX/practical EXE pair exists. The production PEs have not been rebuilt after these experiments.

## Kiểm chứng restoration audit — 2026-12-29 UTC

- Đã đối chiếu source thật với `/tmp/th-nghi-m-working-backup`; các `git diff` rỗng của file untracked không được dùng làm bằng chứng. Working tree hiện có wrapper `V6Agent`, sửa cast trong `vision_v6.c`, nhãn `dpi_done` trong `fishfight_v6.c`, và hai sửa an toàn bộ nhớ trong `vision_v6.c`: clamp flank coordinates theo slice của Python reference, đồng thời đăng ký các pointer do `v6_smooth`/`v6_close1` trả về vào allocation tracker.
- `build_v6.sh` exit `0` sau sửa cuối (`logs_v6/build_v6_script_leak_fix.log`). Hai PE cuối cùng đều `668160` byte: MAX SHA-256 `2e16ff27021adfdd0133bf23ef6ee8566b964c821927bef51e517b18e38d5167`; practical SHA-256 `c35381add98898a0b9c4fb443b1517eb99f2f64d0e1d0f206a55761ff154b704`. `check_v6_delivery.py` exit `0`, `all_static_checks_pass=true`, không forbidden import (`logs_v6/delivery_static_checks_release_audit.log`). Đây chỉ là build PE/static inspection, chưa phải Windows/Roblox runtime proof.
- Sanitizer đã phát hiện và sau đó xác nhận đã sửa: heap-buffer-overflow ở `v6_dark_flanks` khi candidate sát mép ảnh, và leak `769720` byte/462 allocation trên đường candidate bị từ chối. Sau sửa, ASan + UBSan + LeakSanitizer chạy hết `181` ảnh với exit `0` (`logs_v6/vision_san_full_leak_audit2.log`). Semantic output trước/sau bounds fix và giữa hai harness vision đều `0` khác biệt trên bộ 181 ảnh.
- Vision final: `vision_v6_test` SHA `c792554e39cca06a508096844deeda70e539458f0cf576be2e942c7250e64d91`, `vision_v6_test_api` SHA `187c1324ec85d4707c3b8ca52058ec03cccd841c527a3da8f3e0c9ed1330bb7b`; cả hai đạt G1 `8/8`, false positive `0/77`, G2 `87/96`, ảnh máy thật original/crop `2/2`, bench unchanged. Logs: `native_v6_vision_{standard,api}_release_audit.json` và `machine_real_acceptance{,_api}_release_audit.json`. Đây là evidence native/one-frame, không phải real-play hoặc ceiling proof.
- Timing parity qua chính wrapper `V6Agent` mà Windows gọi: G4 `32008/32008` update và `240/240` exact rounds; sub `34092/34092` và `200/200`; fps `20173/20173` và `140/140`; tổng `86273/86273` update, `580/580` round (`parity_agent_api_{g4,sub,fps}_audit.json`). Current native development G4/sub/fps lần lượt `4794/4800`, `1595/1600`, `1677/1680`; API wrapper G4 cũng `4794/4800`; no-press `0`, oracle đầy đủ, bench unchanged. Các kết quả này dùng development seeds `1–4`, không phải holdout.
- v3R2 được rebuild độc lập chỉ để đối chiếu: development G4 `4785/4800`; thí nghiệm speed-range tùy biến cho thấy không có cơ sở đưa fast-leg rule vào production. Không có source v6 production nào được thay đổi cho thí nghiệm này. Chi tiết: `v3r2_g4_dev_verify.json` và các log `v3r2_*_speed`/`locked_speed_dev_*`.
- Holdout seeds `5–6` và full-grid base seed `424242` vẫn chưa được chạy. Chưa có Windows/Roblox runtime test, C1–C5 audit, holdout validation hoặc MAX/ceiling proof. Không upload Drive trong phiên audit này.

## Bàn giao thực dụng — 2026-12-29 UTC

- Đã commit/push checkpoint trước và upload `v6_checkpoint_37500ce.zip` vào Drive `07_v6/_checkpoint`; sau đó tiếp tục đúng mục tiêu thực dụng, không tối ưu MAX.
- Bản chính `FishFight_Bot_v6.exe` SHA-256 `e4da557d2d7d3869efa43c29805fdd7f6d41e1fe0b0a2f50f97a06887716f0ee`; đã thêm `dry` để không gửi phím, bỏ memory-info API khỏi source và thêm bộ đếm `WAKE(Sleep/timer)`. Static audit cả practical/MAX pass, không forbidden import.
- G4 original production wrapper và locked port đều `4794/4800 = 99,875%`, no-press `0`, bench unchanged. Fresh v3R2/v6 speed bằng script nguyên bản: v6 với adapter match reset `2396`, `2375`, `2308` trên ba dải, đều không thấp hơn v3R2 `2386`, `2348`, `2304`; proxy cũ không gửi M cho kết quả thấp hơn và đã ghi rõ trong `BAO_CAO_v6.md`.
- Vision standard/API: G1 `8/8`, FP `0/77`, G2 `87/96`; máy thật original/crop `2/2` mỗi binary; sanitizer 181 ảnh exit `0`.
- `BAO_CAO_v6.md`, `SHA256SUMS_v6.txt`, `DOC_TRUOC_v6.md` và exe được đưa vào repo/Drive. Chưa chạy Windows/Roblox thật, holdout, pin/wake thật hoặc ceiling proof; đây là bản thực dụng tốt nhất, không tuyên bố hoàn hảo.
