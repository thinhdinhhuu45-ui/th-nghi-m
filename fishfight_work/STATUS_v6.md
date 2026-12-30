# TRẠNG THÁI v6 — 2026-12-29 (UTC)

## Đã xong và đo được
- Sandbox đã được tạo lại; source/exe/log v6 trước reset **không còn** trong workspace và không có bản v6 trên origin. Không coi kết quả parity/vision trước reset là bằng chứng hiện tại.
- Đã phục hồi gói v5 vào `fishfight_work/recovered_v5/fishbot_v5/`; bản sao bench đã được đưa vào `fishfight_work/recovered_bench/fishbot/`.
- Verify bench lần đầu trong workspace: `verify OK`, `ROOT_SHA256=350d30c5435b3c5f81b1735af8cccba8196a68ba7dbfbe14598ffaa7796a59e3` (93 tệp). Bench chưa được sửa.
- Đã tạo môi trường Python riêng ở `/tmp/fishbot-venv` với NumPy/SciPy/OpenCV và Zig 0.13.0 để chạy lại bench; đây là môi trường tạm, không phải phụ thuộc của exe.
- Smoke test trên bench phục hồi: **ALL PASS**; G1 **8/8 ảnh dương, 0/77 ảnh âm**, detector trung bình 22,7 ms/ảnh; `prev_box` trung bình 20,5 → 11,4 ms (log `recovered_bench/smoke.log`, `g1.log`).
- Đã kiểm tra Drive: chỉ tìm thấy `BO_KIEM_v6.zip` và `LENH_V6.md` khi tìm `v6`; không tìm thấy source/exe v6. `BO_KIEM_v6.zip` là bộ đo C# cũ, không phải source v6.

## Đang làm
- Chạy smoke test và Gate 1 trên bản bench đã phục hồi; kết quả sẽ được ghi vào log và cập nhật vào file này.
- Chuẩn bị lại source C v6 từ nguồn Python đã khoá, không dùng dữ liệu bench để tune và không nới bench.

## Việc tiếp theo
1. Đọc kết quả smoke/G1, ghi số đo thật; nếu có lỗi phải sửa mã bot, không sửa bench.
2. Hoàn tất một lượt nghiên cứu C theo yêu cầu, ghi truy vấn/ngôn ngữ/nguồn/ngày vào `NGHIEN_CUU.md`, rồi tiếp tục port.
3. Dựng lại harness C/Python parity, đo C5 theo từng chặng và kiểm tra hai cấu hình MAX/thực dụng từ cùng source.
4. Chỉ giao hai exe khi có bằng chứng chạy lại; chưa có bằng chứng Windows/Roblox thật trong sandbox này.

## Giả định và giới hạn
- Mô phỏng và harness Linux chỉ là bằng chứng bổ trợ, không thay thế Windows/Roblox thật.
- Không có `STATUS_v6.md`, `NGHIEN_CUU.md`, đo C5, hai exe v6 hoặc gate mới trước lần ghi này.
- Các số v47/0,3 ms trong `LENH_V6.md` là tuyên bố chưa kiểm chứng và không được dùng làm bằng chứng.
