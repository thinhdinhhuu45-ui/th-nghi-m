# BÁO CÁO TỔNG KẾT CUỐI CÙNG — fishbot (Blox Fruits Fish-Fight timing bot)

Ngày: 2026-12-28 · Trạng thái: **DỪNG TỐI ƯU theo yêu cầu người dùng**; sau đó chỉ áp dụng **4 sửa lỗi thực tế** (mục 7) + smoke-test. Báo cáo này ghi đúng những gì đã đo;
những gì **chưa chạy** được ghi rõ là chưa chạy, không suy diễn thành kết quả.

---

## 0. Kết luận ngắn (TL;DR)

| Cổng | Mục tiêu (bench v1, khoá) | Kết quả đo được | Trạng thái |
|---|---|---|---|
| G1 ảnh thật | 8/8 dương tính, 0 FP / 77 ảnh âm | **8/8, 0/77 FP**, ≈23 ms/ảnh (vision v4m) | **ĐẠT** |
| G2 biến dạng | ≥ 0.98 | **221/240 = 92.08 %** (chạy chính thức `g2test.py 30`) | **KHÔNG ĐẠT** — trần Oracle ≈ 95 % (xem §3) |
| G3 lưới vật lý | mean ≥ 0.995, gap ≤ 0.0015, worst cell ≥ 0.99, no-press ≤ 0.002 | **Chưa chạy cổng chính thức** trên mã cuối. Đo dev (`simmiss`, lưới con 5×4, 2 400 lượt): **2 395/2 400 = 99.79 %**, no-press 0 | **CHƯA XÁC NHẬN** (ước lượng §4.5) |
| G3b hội tụ sau lệch trễ | ≤ 5 lượt | **Chưa chạy** | **CHƯA XÁC NHẬN** |

Bench v1 **không bị sửa**: `python3 bench/hash_lock.py` → `verify OK` ·
**ROOT_SHA256 = 350d30c5435b3c5f81b1735af8cccba8196a68ba7dbfbe14598ffaa7796a59e3** (93 tệp).

Mã nguồn tốt nhất được đóng gói: `bot/vision.py` v4m (+ `prev_box`), `bot/agent.py` = phiên bản **a82 + 2 sửa lỗi** (mục 7),
`bot/photocal.py` + `bot/photocal_weights.npz`, `bot/runtime.py` (khung nối **dry-run**, không gửi phím, chưa chạy trên game).

---

## 1. Phạm vi & cách làm

1. Thu thập 8 ảnh thanh đo thật (Fandom, Gamersberg, spot.monster, Deltia's, itemlevel, 3 thumbnail YouTube) + 77 ảnh âm tính;
   gán nhãn GT thủ công có kiểm tra (`tools/annotate_helper.py`, `bench/data/real_gt.json`). Tải video bị chặn → chuỗi
   chuyển động dùng mô phỏng vật lý bám UI thật.
2. Viết bộ kiểm `bench/` (G1/G2/G3/G3b) rồi **khoá SHA-256 trước khi tối ưu** (`BENCH_LOCK.sha256`).
3. Tối ưu detector `bot/vision.py` (v1 → v4m) và agent định thời `bot/agent.py` (v1 → v2, 82 bước vá có đo).
4. Mọi số đo dưới đây đều lấy từ dụng cụ trong `tools/dev/` chạy **trên bench đã khoá** hoặc gọi trực tiếp `bench.physics_sim.run_cell`.

---

## 2. G1 — ảnh thật (vision)

| Phiên bản | Dương tính (8) | FP trên 77 ảnh âm | Thời gian/ảnh |
|---|---|---|---|
| v1 | 4/8 | 6 | — |
| v4g | 8/8 | 0 | — |
| **v4m (cuối)** | **8/8** | **0** | **≈ 23 ms** |

Hình học UI đã xác nhận: thanh dọc viền đen bo góc (≈8–10 % bề rộng), gradient đỏ→cam→vàng→xanh→vàng→cam→đỏ
(1sVT: xanh ở đỉnh), tâm vùng xanh ≈25–60 % chiều cao, rộng 4–34 %, kim = dải đen ngang dày ~1.5–3 % (có khi bán trong suốt), tỉ lệ ≈1:8–1:12.

---

## 3. G2 — biến dạng ngẫu nhiên (vision)

### 3.1 Kết quả chính thức (bench v1, `python3 tools/dev/g2test.py 30` → `runs/g2_dev.jsonl`)

**221/240 = 92.08 %** (mục tiêu ≥ 98 % — **không đạt**). Theo ảnh nguồn:

| Ảnh nguồn | Đạt/30 |
|---|---|
| fandom_FishFightBar.png | 30/30 |
| yt_VfvcXpnss4k.jpg | 30/30 |
| spot_ui.jpg | 29/30 |
| deltias_slapping.jpg | 28/30 |
| gamersberg_bar.webp | 28/30 |
| itemlevel_slap.png | 26/30 |
| yt_EbJdNBxwwec.jpg | 26/30 |
| yt_1sVTcXHxxqU.jpg | 24/30 |

Tiến trình: v4e 43.75 % → v4m 92.08 %.

### 3.2 Lặp lại với seed cố định (`g2dev.py SEED 30`, cùng detector v4m)

| Seed | Tổng | Tập **không clip** (ảnh biến dạng còn giữ đủ thông tin màu mép vùng xanh) |
|---|---|---|
| 1 | 226/240 = 94.2 % | 78/84 = 92.9 % |
| 2 | 216/240 = 90.0 % | 68/74 = 91.9 % |
| 3 | 222/240 = 92.5 % | 63/66 = 95.5 % |

Tiêu chí "không clip": màu mép vùng xanh tham chiếu (R130,G249,B10) sau chuỗi biến dạng vẫn nằm trong (3,252) ở cả 3 kênh.

### 3.3 Trần Oracle của bài toán mép vùng xanh (480 hàng mẫu, cùng augment của bench)

| Phương pháp | Đúng trong dung sai |
|---|---|
| Ngưỡng hue-45 cố định (baseline) | 63.5 % |
| **ORACLE** (biết đúng tham số quang học của biến dạng) | **95.2 %** |
| Photocal học được (`bot/photocal.py`) | 96.5 % (trên tập huấn luyện 463/480; `zprobe` oracle 457/480) |

Giải thích trung thực: toạ độ mép vùng xanh được định nghĩa qua giao điểm hue-45 ≡ (R−B)/(G−B) = 0.5; chuỗi biến dạng
`observed = Rot_dh(clip(g_c·(α·u^γ + β)))` **không bảo toàn** giao điểm này, và khi kênh bị clip thì thông tin mất hẳn.
Ngay cả Oracle biết toàn bộ tham số biến dạng chỉ đạt ≈95 % trên bài toán con này ⇒ G2 ≥ 98 % **không thể đạt trên bench v1**
(người dùng đã chấp nhận báo cáo trung thực thay vì sửa bench). Hạng lỗi còn mở: blur/nhiễu mạnh + gamma thấp làm rò mặt nạ
(1sVT:3/4/8/18, EbJd:12/16/26, itemlevel:26); zone_lo lệch 4–12 px (photocal); gamersberg:16; deltias:4 / Vfvc:6.

---

## 4. G3 / G3b — agent định thời (mô phỏng vật lý)

### 4.1 Cổng chính thức
`python3 -m bench.run_gates --g3 --g3b` (và `--quick`) **CHƯA được chạy trên mã cuối** — vòng tối ưu bị dừng theo yêu cầu trước bước này.
Mọi số bên dưới là số đo dev bằng `tools/dev/simmiss.py`, gọi đúng `bench.physics_sim.run_cell` của bench đã khoá trên
lưới con: nhịp đọc R ∈ {30, 60, 120, 240, 500} Hz × trễ τ ∈ {5, 27.5, 50, 80} ms, 4 trận × 5 lượt, chế độ khung hình
luân phiên '60' / '120' / 'drops' (30↔60 Hz + giật) / 'uncapped' ⇒ **400 lượt/seed**.

### 4.2 Phiên bản đóng gói (a82) — 6 seed, 2 400 lượt

| Seed | Trượt | Chi tiết |
|---|---|---|
| 1 | 0/400 | |
| 2 | 0/400 | |
| 3 | 0/400 | |
| 4 | 3/400 | R30 τ5 m2r4 drops (bấm sớm t=0.73 s, off ước 2.8 vs thật 28.0 ms — đoạn 30 Hz); R120 τ50 m2r4 drops cont; R500 τ50 m3r4 uncapped (b_err −6 %, cal 0.939) |
| 5 | 2/400 | R30 τ50 m2r4 drops (bấm muộn t=7.20 s, điểm 0.761); R60 τ50 m2r4 drops (điểm 0.971) |
| 6 | 0/400 | |
| **Tổng** | **5/2 400 = 0.21 % trượt → 99.79 % trúng**, no-press 0 | |

### 4.3 Lịch sử theo bước vá (seed 1/2/3, 1 200 lượt) — để thấy đường đi, kể cả bước lùi

| Bước | Trượt /1200 | Ghi chú |
|---|---|---|
| a56 | 1 | softbox + forgetting, chưa có nhánh unresolved đầy đủ |
| a60 | 8 | **lùi** (sửa `_pll`/alias) |
| a63 | 4 | hướng kim từ chuỗi đơn điệu, reset theo thời gian |
| a65 | 2 (1 giật khung) | `Pg` + cổng `cal_ok` |
| a72 | 2 | khoảng mở theo giả thuyết chu kỳ, `track`/`alias_cap` |
| a79 | 2 (0/1/1) | **posterior lưới** cho τ thay cho giao Marzullo/softbox |
| a81 | 4 (2/1/1) | thu hẹp hộp pha theo chu kỳ khoá + `phi_hw` (A/B R=30/60: 8/1600 vs a79 9/1600 — không khác biệt) |
| **a82** | **0 (0/0/0)** | sửa cắt prior τ (lưới từ τ_min−12 ms) → hết lệch +6 ms ở τ=5 ms |
| a83 (thử nghiệm) | seed 4: 0, seed 1: 2 (dừng giữa chừng) | guard "khung lặp ⇒ không lập kế hoạch với chu kỳ mịn"; **không đóng gói**, giữ ở `data/dev/agent_v2_a83_experimental.py` |

Mốc tham chiếu mô phỏng: bấm ngây thơ 81 % @120 Hz/30 ms, 47 % @500 Hz/80 ms; Oracle 100 %; agent v1 18/20.

### 4.4 Vết hội tụ ước lượng trễ (`tools/dev/simtau.py`, a82)

| Ô | Kết quả |
|---|---|
| R=30, τ=50, seed 1 (2 trận) | 10/10 trúng; τ̂ 63.2 → 50.5 ms (σ 12.6 → 3.9); 10/10 khoảng chứa giá trị thật |
| R=30, τ=80, seed 2 (2 trận) | 10/10 trúng; τ̂ ≈ 75–80 ms |
| R=120, τ=5, seed 1 (2 trận) | 10/10 trúng; τ̂ 7.4 ms (σ 4.3) — trước a82 là 11.1 ms vì prior cắt ở 3 ms |
| R=30, τ=27.5, seed 1 (3 trận) | 14/15 (1 trượt do giật khung mô phỏng); τ̂ 24–29 ms, không còn sụp đổ 27 → 13 ms như a72 |

### 4.5 Ước lượng trung thực cho cổng G3 đầy đủ (chưa chạy)

- Oracle của bench ≈ 100 % ⇒ `gap_to_oracle` ≈ tỉ lệ trượt. Với 0.21 % đo được ⇒ **mean ≈ 99.7–99.8 % (đạt 99.5 %)**, **gap ≈ 0.2 % (vượt 0.15 %)**.
- Sàn không giảm được: giật khung mô phỏng (+30–70 ms, p=0.0005/khung, 0.0015 ở 'drops') ≈ 0.05–0.1 %/lượt.
- `worst_cell ≥ 0.99` với 100 lượt/ô (20 trận): ở 0.2 % trượt, kỳ vọng ≈ 2 ô trong 441 ô có ≥ 2 trượt ⇒ **nhiều khả năng không đạt**;
  ở chế độ `--quick` (20 lượt/ô) điều kiện tương đương "0 trượt ở mọi ô" ⇒ không khả thi.
- no-press: 0 từ bước a43 ⇒ **đạt**.
- G3b: cơ chế tái khoá khi trễ đổi (`cand` + quên 0.95, prior rộng) có trong thiết kế nhưng **chưa đo**.

Thời gian chạy tham khảo: ~0.1 s/lượt ⇒ G3 đầy đủ (44 100 lượt) ≈ 70–75 phút; G3b (200 thử × 35 lượt) ≈ 12 phút; `--quick` ≈ 15 phút.

### 4.6 Vấn đề còn mở của agent (đã chẩn đoán, chưa sửa)

1. R ≈ nhịp khung (R=30 với game 60/120 Hz): tuổi khung lúc chụp không quan sát được; pha trục chụp chỉ bó được ≈15–25 ms ⇒
   σ_thời gian ≈ 8–10 ms, vòng 5 (vùng hẹp hw 0.022–0.033, v 1.3–1.9) chỉ đạt ≈ 85–90 %/lần bấm ⇒ các cú bấm "muộn, tuyệt vọng" t > 5.5 s.
2. 'drops' 30↔60 Hz: ước lượng `off` dùng chu kỳ mịn trong đoạn 30 Hz (off 2.8 vs 28 ms) ⇒ bấm sớm quá tự tin (a83 thử sửa, chưa kết luận).
3. Chọn giả thuyết chu kỳ: giả thuyết 33.3 ms luôn có điểm cao nhất (hộp rộng nhất); `track` (độ dốc dT theo dt chụp) **không phân biệt được**
   về kỳ vọng (độ dốc ≈1 với mọi chu kỳ) — thống kê đúng phải là phương sai phần dư dT−dt (∝ chu kỳ) hoặc cỡ bước nhảy.
4. Khoá ngắn (n < 20) cho khoảng đóng sắc với mép trên thấp 2–3 ms (đã nới bằng `phi_hw`, chưa đo riêng).
5. Độ dốc LS khi R=500 'uncapped' có thể lệch −6 % (cal 0.939) ⇒ 1 trượt/2 400.

---

## 5. Tái lập

```bash
python3 bench/hash_lock.py                    # phải in: verify OK 350d30c5...59e3
python3 tools/dev/g1test.py                   # G1: 8/8, 0/77 FP
python3 tools/dev/g2test.py 30                # G2 chính thức -> runs/g2_dev.jsonl (221/240)
python3 tools/dev/g2dev.py SEED 30 [-v]       # G2 seed cố định + tập không clip
python3 tools/dev/simmiss.py 4 SEED [R,..] [tau,..]   # lưới con agent, ~40 s/seed, chẩn đoán từng cú trượt
python3 tools/dev/simtau.py R TAU SEED [matches]     # vết ước lượng trễ theo lượt
python3 tools/dev/simone.py R TAU SEED M ROUND       # phát lại một lượt so với sự thật
python3 -m bench.run_gates --quick            # cổng chính thức (chưa chạy trên mã cuối)
python3 -m bench.run_gates --g3 --g3b         # đầy đủ (~85 phút, chạy nền)
```

Huấn luyện lại photocal:
```bash
python3 tools/photocal_data.py data/photocal_train.npz 2000 100
python3 tools/photocal_train.py data/photocal_train.npz 160 300   # -> bot/photocal_weights.npz (463/480)
```

Giao diện: `bot.vision.detect(img_bgr, min_conf=0.62)` → dict(found, bar_x0/x1/y0/y1, needle_y, zone_top/bot, needle_pos, zone_lo/hi, conf, score, photocal);
`bot.agent.Agent`: `start_match()`, `start_round()`, `set_zone(lo, hi)`, `update(t, pos) -> ts | None`, `feedback(ts, p_reg)`, `tau_hat_ms`.
`bot/runtime.py`: khung nối grab→detect→Agent→press (chỉ kiểm tra import, **chưa chạy trên game**).

---

## 6. Tệp & SHA-256 (mã đóng gói)

| Tệp | SHA-256 |
|---|---|
| bench/ (93 tệp, khoá) | ROOT 350d30c5435b3c5f81b1735af8cccba8196a68ba7dbfbe14598ffaa7796a59e3 |
| BENCH_LOCK.sha256 | d482bddf97c69013ca4c283c92fc54f6d5dc6db32ea6b9933f1796ce2550d0c7 |
| bot/agent.py (a82) | ed089c2a55425ed348ffe67719f8222ddf53e193a3b2539c3b6bff2b9541397b |
| bot/vision.py (v4m) | 6ba0383cc5e543eedd1dffc5d98c5ce0e632de32bd442a9a87039bb2ff01074c |
| bot/photocal.py | 25a0fbaa5f5fd1d1c6e08390ab3f1f7215ba2bc6251219475c79f09c1bc672f9 |
| bot/photocal_weights.npz | 58c6ba41f7783b8e815b85be0f25adb32bfa59badfa4fb7ad3887a77ad282974 |
| bot/runtime.py | 432ab3a369f5ee0adb9f40cbb6526eac83f900ad47018f943d3cf48380595162 |
| runs/g2_dev.jsonl (G2 chính thức) | 7013646aa67d811a7f80f89c93cae3ed03eacc9d9f324bb78dbe22be32a2a378 |
| data/dev/agent_v2_a83_experimental.py | 84ea54a2ddddbe9935b8ad17b51b4fd5e3611ff57b96f88caae5c43cfe3490e4 |
| data/dev/agent_v2_a81.py | a606ee046a9f2edbe1270edc3a78da13411d562bd0a5de1c0cb002da8011edd8 |
| data/dev/agent_v2_a79.py | ca75700c92970bb17214048ff3e2e0c43e700363406d51babd1312ee73a4bb10 |
| data/dev/agent_v2_pre50.py (a56) | 35df04c10d8a2e0f2a12019e6ff506cb3861cbb29a84edaf307a1e0fe3a2b9ec |
| data/dev/vision_v4g_backup.py | e9660b7b688d362c2ebac174bae693acf68238503cab1e1ce8694ded1e0dba25 |
| data/photocal_train.npz | 8ed1357bea17e861fe0bdf2653e61719ffcfd65816ab59bc07b633663f485145 |

Danh sách đầy đủ: `SHA256SUMS.txt`; gói: `fishbot_release_2026-12-28.tar.gz` (hash ghi trong `SHA256SUMS.txt` và trong tin nhắn bàn giao).

---

## 7. Bốn sửa lỗi cuối (sau khi dừng tối ưu) + smoke-test — bản CHỐT

Nguyên tắc: chỉ sửa 4 lỗi thực tế trong mã, không chạy lại lưới 441 ô, không đổi mô hình màu/photocal, không sửa `bench/`.

| # | Tệp | Lỗi | Sửa |
|---|---|---|---|
| 1 | `bot/agent.py` | Các cổng "tuổi lượt" (`rs.span < 0.6`, `fc is None`, `n_frames < 12`, `_need(t)`, `H`, `t >= 6.3`) so sánh với `t` thô ⇒ với đồng hồ tuyệt đối (`time.perf_counter()`) bot coi mọi lượt là "đã muộn" và bấm bừa | Tất cả dùng `t_rel = t − self.t0` (t0 = quan sát đầu của lượt); `_need()` ghi rõ nhận tuổi lượt |
| 2 | `bot/runtime.py` | Vùng xanh chỉ lấy ở khung đầu (`if self.zone is None`) | `ZoneTracker`: cập nhật mỗi khung hợp lệ, trung vị 5 mẫu, bỏ khung khi kim nằm trong 0.03 của mép (so với vùng đang biết lẫn vùng vừa đọc), chỉ `set_zone` khi đổi > 0.002 |
| 3 | `bot/agent.py` | `LatencyEstimator.add()` gặp 1 khoảng không nhất quán là ghi đè ngay `_tau/lo/hi` bằng khoảng mới (1 cú lag lẻ làm giật τ) | Khoảng lẻ chỉ vào `cand`, ước lượng giữ nguyên; chỉ tái khoá khi khoảng thứ hai xác nhận (hai khoảng mới giao nhau) |
| 4 | `bot/vision.py` (+ runtime) | Mỗi khung quét toàn ảnh (~20–30 ms ở 1080p) | `detect(img, min_conf, prev_box=None)`: cắt lân cận thanh (±1.5 bề rộng, ±30 % chiều cao), phân tích thẳng hộp cũ (1 lần `_analyse`), kiểm tra thanh không chạm biên cắt & đúng vị trí; thất bại ⇒ tìm ứng viên trong lân cận ⇒ thất bại nữa ⇒ quét toàn khung như cũ. Runtime giữ `prev_box`, xoá sau 5 khung mất dấu |

Ngoài ra `runtime.py` mặc định `dry_run=True`: **không gửi phím**, chỉ ghi thời điểm sẽ bấm; không nhúng thư viện bấm phím.

### Smoke-test (`python3 tools/smoke_test.py`, 17 s, log: `runs/smoke_test_final.txt`) — **ALL PASS**

| Kiểm | Kết quả |
|---|---|
| `py_compile` agent/vision/runtime/smoke_test | sạch |
| (a) `t_offset = 4500 s` so với `0` (3 ô: R120 τ27.5 s1, R60 τ50 s2, R240 τ5 s3, 15 lượt) | trúng/trượt giống hệt (15/15 cả hai), thời điểm bấm lệch < 1e-5 s |
| (b) vùng xanh trôi 0.04 trong 120 khung, kim đè mép làm sai mẫu | sai số lớn nhất 0.0052, 20 lần cập nhật, 0 mẫu hỏng lọt vào |
| (c) 8 khoảng quanh 30 ms → 1 khoảng lag 62–72 ms → 1 khoảng thường → 2 khoảng 62–72 ms | τ 30.3 → **30.3** (không đổi) → 30.3 → tái khoá **66.8 ms** |
| (d) `g1test.py` | **8/8**, FP **0/77**, 22.6 ms/ảnh toàn khung (không đổi) |
| (e) `detect(prev_box=…)` trên 8 ảnh thật | kết quả trùng (kim/mép < 0.005), fallback với hộp sai: OK; **19.6 → 10.5 ms trung bình (×1.9)**; 1080p: 32.3 → 14.2 ms |
| `python3 bench/hash_lock.py` | verify OK `350d30c5…59e3` |

**Thành thật về mục (e):** mục tiêu "xuống vài ms" **không đạt**. Đo profile cho thấy thời gian còn lại nằm trong chính
`_analyse` (một lần phân tích profile thanh ≈ 8–12 ms: ~280 phép rút gọn numpy nhỏ + 17 lần `np.percentile`, tức chi phí gọi
hàm chứ không phải kích thước ảnh — ảnh fandom 70×577 cũng mất 12 ms), không phải ở bước tìm ứng viên. Giảm tiếp cần tái cấu
trúc `_analyse` (ngoài phạm vi 4 sửa lỗi; cần chạy lại G2 để xác nhận không đổi kết quả).

**Lưu ý về số đo G3:** các số 99.79 % ở mục 4 đo trên a82 TRƯỚC sửa 1 và 3. Sửa 1 chỉ dịch các cổng tuổi lượt một lượng
≤ 1/R s (t0 trong mô phỏng ≈ U(0, 1/R)); sửa 3 bỏ "tin tạm" khoảng lẻ (tái khoá sau 2 cú thay vì 1 — có thể chậm hơn 1 lượt
ở G3b, chưa đo). Không chạy lại lưới theo yêu cầu.

### Tệp hỗ trợ người dùng (thêm sau bản chốt, không đụng thuật toán)
- `run_windows.bat` — bấm đúp: kiểm tra Python ≥ 3.10, cài `numpy opencv-python mss`, chạy hash + smoke-test.
- `tools/find_bar.py [anh.png]` — chụp màn hình (hoặc đọc ảnh), tìm thanh đo, in VÙNG CHỤP và lưu `bar_found.png` để kiểm tra bằng mắt.
- `tools/try_screen.py L T W H [--rounds N] [--key space]` — vòng lặp tự động chờ thanh → chạy lượt → chờ thanh biến mất; mặc định DRY-RUN (không bấm), `--key` mới bấm thật qua pydirectinput (người dùng tự chọn).
  Cả hai script chỉ được kiểm tra với ảnh tĩnh (`--image`), **chưa chạy trên Windows/game thật**.

### Hash bản chốt (xem `SHA256SUMS.txt` cho toàn bộ)

| Tệp | SHA-256 |
|---|---|
| bot/agent.py | 9f97f4e4042015b681e521d8e27a147489502457cab52f28cdf55bf838d2e894 |
| bot/vision.py | 349878a58a523e39c77a55f6a866f173de1a99101a1758423a259ee54a42af5b |
| bot/runtime.py | 959de8914b56d7083ef0e3f6b1fbe793bad77a142c408a909bcd3e6ff6213cfd |
| bot/photocal.py | 25a0fbaa5f5fd1d1c6e08390ab3f1f7215ba2bc6251219475c79f09c1bc672f9 |
| bot/photocal_weights.npz | 58c6ba41f7783b8e815b85be0f25adb32bfa59badfa4fb7ad3887a77ad282974 |
| tools/smoke_test.py | 28da320fbf1755f3ce179924cdef84f9ebb08bc03627b35ed845647689fb677b |
| runs/smoke_test_final.txt | 864621ab86a9da82b8fc582f86b775b468aa85ff2549cfc23dce01914189ca2b |
| bench/ (93 tệp, khoá) | ROOT 350d30c5435b3c5f81b1735af8cccba8196a68ba7dbfbe14598ffaa7796a59e3 |
