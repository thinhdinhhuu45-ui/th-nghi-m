# SỔ TAY (NOTEBOOK) — Blox Fruits Fish Fights timing bot

## 0. Dữ liệu thật đã thu thập (2026-12-28)
- Fandom wiki `File:FishFightBar.png` (70x577, thanh đo đơn lẻ), Gamersberg bản thu nhỏ (22x181)
- spot.monster `Blox-Fruits-Fish-Fight-Minigame-UI.jpg` (1200x675 toàn màn hình)
- Deltia's Gaming `slapping-Sharkman-Master...jpg` (1920x1080, vùng xanh hẹp, kim trong vùng xanh)
- itemlevel.net `Sharkman-Slap-Battle-in-Blox-Fruits.png` (1281x656, vùng xanh rất hẹp ~4.6%, kim mờ bán trong suốt)
- YouTube maxresdefault thumbnails: EbJdNBxwwec, VfvcXpnss4k, 1sVTcXHxxqU (1280x720)
- Loại: VW25QkNlIMk (chữ che gần hết thanh, không đọc được vùng xanh)
- 77 ảnh âm tính (thumbnail/arena không có thanh đo) -> kiểm tra khóa an toàn (không được báo "thấy thanh").
- YouTube/TikTok/Invidious/Piped chặn tải video từ IP sandbox => chuỗi chuyển động được tạo bằng mô phỏng vật lý
  bám sát UI thật (thanh dọc, kim đen ngang dày ~2% thanh, vùng xanh vị trí & độ rộng thay đổi).

## 1. Quan sát UI thật
- Thanh dọc viền đen bo góc; gradient đỏ -> vàng -> XANH -> vàng -> đỏ, vùng xanh KHÔNG cố định giữa thanh
  (0.25..0.67 vị trí; độ rộng 4.6%..34% chiều dài thanh).
- Kim = dải đen ngang rộng hơn thanh, dày ~1.6-3% chiều dài thanh; có ảnh kim bán trong suốt (itemlevel).
- Ground truth: 8 ảnh, gán nhãn bằng profile 1-D + kiểm tra mắt (xem tools/annotate_helper.py);
  fandom vs gamersberg (cùng ảnh, 2 tỉ lệ) cho vị trí chuẩn hoá lệch nhau < 0.4% => GT nhất quán.

## 2. Bộ kiểm (bench/) — KHÓA SHA-256 trước khi tối ưu bot
- bench/real_eval.py  : G1 ảnh thật (tên file ngẫu nhiên SystemRandom, nạp từ bytes) + 77 ảnh âm tính
- bench/augment.py    : G2 biến dạng ngẫu nhiên SystemRandom mỗi lần chạy (scale 0.35-2.2, sáng/tương phản/gamma,
                        lệch màu, blur, nhiễu, JPEG, cắt viền, che chắn ngoài thanh), GT biến đổi theo affine
- bench/physics_sim.py: mô phỏng 60/120/tụt FPS(60<->30 + giật)/uncapped, jitter trễ ±2ms, trễ 5..80ms,
                        nhịp đọc 30..500Hz (21x21 = 441 ô), kim nhanh dần & vùng xanh hẹp dần mỗi lượt,
                        đăng ký bấm theo khung hình, Oracle biết trước tương lai; test lệch trễ ±20..40ms
- bench/run_gates.py  : chạy tất cả cổng, kiểm hash trước & sau
LOCK_HASH=ROOT_SHA256 350d30c5435b3c5f81b1735af8cccba8196a68ba7dbfbe14598ffaa7796a59e3

## 3. Detector (bot/vision.py v4m) — tóm tắt những gì đã học
- Pipeline: tìm ứng viên thanh dọc viền đen (không hạ mẫu 720 px: làm dính UI kề bên) → chuẩn hoá mức đen → mặt nạ gradient
  theo hue (vùng xanh hue 45–95, tiêu chí R/G<0.5 hỏng ở hue 45–48) → cầu nối theo Lref (không dùng 7%·Lcur) → cắt đầu thanh có
  bảo vệ biên, OR mặt nạ cục bộ (mặt nạ toàn cục làm mất hai đầu đỏ sẫm) → kim = chỗ lõm TƯƠNG ĐỐI (kim bán trong suốt),
  bỏ lõm chạm đầu thanh, độ rộng ở nửa độ sâu → mép vùng xanh bằng photocal học (hue-45 ≡ (R−B)/(G−B)=0.5 không bất biến
  dưới chuỗi quang học, phải dự đoán cả alpha; quy tắc R bị clip sáng).
- Kết quả: G1 8/8, 0/77 FP, ≈23 ms. G2 chính thức 221/240 = 92.08 %; trần Oracle mép vùng xanh ≈95.2 % ⇒ ≥98 % không đạt được
  trên bench v1 (báo cáo trung thực, xem REPORT.md §3). Ngõ cụt đã thử: ngưỡng tuyệt đối cho kim, extend() theo cột, ngưỡng cạnh
  0.2 cố định, dip toàn cục 0.16, đảo hue-only/gamma-only/blind-wedge, prefilter màu (75 % FP).

## 4. Agent định thời (bot/agent.py v2, phiên bản a82) — tóm tắt
- Mô hình: vị trí kim = sóng tam giác trong [0.012, 0.988]; khớp LS bền (3 lượt, 500 điểm cuối, pha từ 0.4 s cuối) cho độ dốc b và
  pha a; "đồng hồ khung" gom các lần đọc thành khung (T, lo, hi, n), khoá lưới chu kỳ danh định (8.33/16.67/33.33 ms) bằng `_pll`
  (dung sai 0.07·P), hiệu chỉnh tốc độ `cal` chỉ khi lưới được xác nhận (`cal_ok`).
- Hai chế độ: *resolved* (đọc nhanh hơn khung: sự kiện khung thật) và *unresolved* (đọc ≤ nhịp khung: chỉ biết khung xuất hiện
  trong khoảng giữa hai lần đọc) — ở chế độ sau pha lưới được ước lượng trên trục chụp bằng giao mềm các hộp (phi, phi_sig, phi_hw).
- Ước lượng trễ τ: mỗi cú bấm cho một khoảng (khung đăng ký = khung đầu tiên sau khi tín hiệu tới): khoá → khoảng đóng
  (T_reg−P, T_reg] ± sai số pha; không khoá → khoảng MỞ theo giả thuyết chu kỳ (8.3/16.7/33.3/không) với độ chùng phụ thuộc giả
  thuyết; posterior τ trên lưới 0.2 ms, sàn ngoại lai 3 %/cú, quên 0.95^tuổi, điểm ước lượng = trung bình của tâm khoảng 68 % và kỳ vọng.
- Lập kế hoạch: kế hoạch 'frame' (nhắm một khung cụ thể, hỗn hợp theo lệch m khung, hai chiến lược lead: giữa cửa sổ hoặc mép),
  'probe' (thăm dò mép cửa sổ khi đã chắc), 'cont' (nhắm tâm vùng khi không khoá); ngưỡng điểm cần thiết giảm theo thời gian
  (0.985 → 0 sau 6.3 s); hỗn hợp chuyển nhịp cho 'drops' (`volatile`, p_sw).
- Số đo (lưới con 5×4, bench khoá): a82 2 395/2 400 = 99.79 %, no-press 0; lịch sử và chẩn đoán từng cú trượt ở REPORT.md §4.
  Cổng G3/G3b chính thức CHƯA chạy trên mã cuối (dừng theo yêu cầu).
- Bài học chính: (1) khoảng rộng ~60 ms của cú bấm không khoá kéo lệch plateau ⇒ phải mở khoảng theo giả thuyết; (2) phi_sig từng
  quá tự tin (2.2 ms cho plateau 15 ms) ⇒ dùng sai số đều trên plateau; (3) cắt prior τ quá sát làm lệch +6 ms ở τ=5 ms;
  (4) `track` (độ dốc dT theo dt chụp) không phân biệt chu kỳ về kỳ vọng — cần phương sai phần dư; (5) mọi thay đổi hành vi làm
  dịch luồng RNG của bench ⇒ chỉ so sánh bằng nhiều seed (A/B 1 600 lượt R=30/60: a81 8 vs a79 9 — không khác biệt).

## 5. Bản chốt (sau khi dừng tối ưu): 4 sửa lỗi thực tế + smoke-test
- agent: cổng tuổi lượt dùng t_rel = t − t0 (đồng hồ tuyệt đối an toàn); LatencyEstimator không tin tạm 1 khoảng lẻ (chờ khoảng thứ 2).
- runtime: ZoneTracker cập nhật vùng xanh liên tục (trung vị 5, bỏ khung kim đè mép); dry_run mặc định, không gửi phím; dùng prev_box.
- vision: detect(prev_box=…) phân tích lân cận thanh: 19.6 → 10.5 ms (×1.9; 1080p 32 → 14 ms), kết quả trùng, fallback toàn khung.
  Không xuống "vài ms" được vì chi phí nằm trong _analyse (~280 phép numpy nhỏ + 17 percentile ≈ 8–12 ms/lần).
- Smoke-test ALL PASS (tools/smoke_test.py, runs/smoke_test_final.txt); G1 8/8, 0/77 FP; bench hash verify OK. Chi tiết: REPORT.md §7.
