# 08_anh_may_that — ảnh màn hình THẬT từ máy của người dùng

Ngày chụp: 30/12/2026, 20:53 (giờ Việt Nam). Đây là ảnh đầu tiên chụp trực tiếp trên máy sẽ chạy bot
(các ảnh trong 03_anh đều lấy từ mạng).

## Thông tin máy / cảnh
- Laptop, Windows 11, đang chạy pin (77 %). Độ phân giải thật của ảnh: 1920×1200 (không bị thu nhỏ).
- Roblox chạy ở cửa sổ phóng to (có thanh tiêu đề "Roblox" và taskbar), KHÔNG toàn màn hình.
- Game: Blox Fruits, NPC "Sharkman Master", nút "SLAP!" — chính là minigame thanh canh thời gian của dự án.
- Trong ảnh còn 2,5 tim (3 ô tim ở giữa trên). Không biết đang ở vòng mấy.

## Hình học thanh (đo bằng script màu trên ảnh gốc, toạ độ điểm ảnh, gốc trên-trái)
| Thứ | Giá trị |
|---|---|
| Thanh (phần màu, không tính viền) | x 1516–1566 (rộng 51 px), y 310–930 (dài 621 px) |
| Viền đen | 5 px: cột 1511–1515 và 1567–1571, hàng 305–309 và 931–935 |
| Kim | dải đen 15 px, y 555–569, tâm 562 → vị trí 0,4058 tính từ đỉnh |
| Vùng xanh | y 564–676 (113 px = 18,2 % thanh), tâm 620 = tâm thanh; mép trên bị kim che, ước lượng theo đối xứng |
| Dải màu | đỏ 311–407 → chuyển 408–429 → vàng 430–563 → XANH 564–676 → vàng 677–810 → chuyển 811–832 → đỏ 833–929 |

File `MAY_THAT_gt.json` ghi đúng các số trên theo định dạng của `bench/data/real_gt.json`
(có thêm `border_px` và `note`). File `MAY_THAT_crop_thanh.png` là phần cắt quanh thanh (x 1470–1612, y 260–980) để xem nhanh.

## Lưu ý khi dùng
- Chỉ là MỘT khung hình: không có thông tin về tốc độ kim, tần số khung hình hay độ trễ của máy.
- Kim nằm ngay mép trên vùng xanh, nên đây là ca thử tốt cho việc tách kim khỏi vùng xanh.
- Không có ảnh "không có thanh" của cùng màn hình; có thể tạo ảnh âm tính bằng cách che vùng thanh.
- Bench gốc (05_bench_python) KHÔNG được sửa; ảnh này dùng làm bộ thử THÊM.
