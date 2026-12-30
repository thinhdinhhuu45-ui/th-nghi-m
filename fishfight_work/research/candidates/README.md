# FishFight v6 — nghiên cứu ứng viên (không phải mã sản phẩm)

Ngày khảo sát: 2026-12-29 UTC. Thư mục này lưu bằng chứng tra cứu để kiểm lại; không có tệp nào ở đây được tự động import vào agent hoặc bench. Các tệp cấu hình theo máy/log runtime bị upstream `.gitignore` bỏ qua không được commit; `source_manifest.json` liệt kê rõ chúng.

## Ứng viên đã khảo sát

| Ứng viên | Commit/source trong repo | Kỹ thuật có thể liên quan | Quyết định |
|---|---|---|---|
| `kellantk/Scrooms-Macro` | `115292971a0f7734621551071c71a02b6d921687`, MIT; `Scrooms-Macro-main/` | Đọc màn hình, fit vận tốc/pha, auto-tune latency từ ảnh kim dừng. | Chỉ là ứng viên tham khảo. Chưa được dùng trong v6; phải kiểm trên bench gốc + holdout + ảnh thật trước khi cân nhắc. |
| `GooseWithTheStories/Slayers-2-fishing-farm` | `cb44148c07cabeee8ea0d2b79fcb017d320f3077`; `Slayers-2-fishing-farm-main/` | Fit cả quỹ đạo, ước lượng latency/gia tốc, bù lệnh đã gửi. | Khác plant (marker double integrator); không copy hằng số/controller. Không thấy LICENSE trong tree đã tải; snapshot chỉ để review, chưa bench. |
| `longerhumid/scm-macro` | `77b4c0da6dd708461b3b94ceefa5d51f734edc0a`; chỉ README/LICENSE | Timing bar, đo lại sau khi bấm. | Loại khỏi việc port: giấy phép proprietary và không có source để kiểm cài đặt. |
| `brageat/skillsnap` | Truy cập repo trả 404 lúc khảo sát | Thanh skill check, bù lead. | Không có source kiểm chứng; không dùng. |
| Các kết quả executor/Lua/inject trong tìm kiếm, gồm `Sxowy/fish` và `devzfishit/fishit` | Không dùng làm ứng viên hợp lệ. | Không suy ra độ chính xác hoặc tính an toàn từ README/tuyên bố. | Loại theo yêu cầu: inject/đọc bộ nhớ/executor. |

## Nguồn toán/kỹ thuật

- [Quantized-position velocity estimation](https://pmc.ncbi.nlm.nih.gov/articles/PMC13766161/): gợi ý estimator cho phép đo vị trí lượng tử; chỉ dùng nguyên tắc, không copy hằng số.
- [Triangle wave](https://en.wikipedia.org/wiki/Triangle_wave): biểu diễn sóng tam giác dùng để unfold; chưa chứng minh thắng bench FishFight.
- [Latency-aware skill selection/timing](https://arxiv.org/abs/2611.07964): gợi ý bài toán chọn thời điểm có latency; chưa dùng trong code.
- [Marzullo interval](https://www.csl.sri.com/~rushby/papers/sensors.pdf): chỉ áp dụng khi giả thuyết sensor/outlier đúng; không thay posterior locked bằng một giao khoảng đơn giản.
- Particle filter với mô hình nảy chỉ là truy vấn kỹ thuật; chưa có source/kết quả đủ để áp dụng vào bench.

## Quy tắc kiểm trước khi dùng

1. Chạy công thức/reference trên ca có đáp án hoặc mô phỏng có lời giải kín; so từng quyết định nếu có reference.
2. Chạy bench gốc nguyên bản, không tune trên dữ liệu đánh giá; tách dev/holdout.
3. Chạy ảnh thật và ảnh âm; không dùng “100%” từ README làm bằng chứng.
4. Chỉ áp dụng nếu bench tốt hơn trên holdout và cài đặt được chứng minh đúng. Nếu không, giữ locked agent.

Trạng thái hiện tại: chưa có ứng viên ngoài `agent_locked.py` nào được đưa vào sản phẩm. Các kết quả benchmark của locked/C port nằm ở `fishfight_work/logs_v6/`.
