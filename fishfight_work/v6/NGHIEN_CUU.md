# NGHIÊN CỨU C — FishFight v6

Ngày ghi: **2026-12-29 (UTC)**. Đây là lượt nghiên cứu trước khi port; không lấy hằng số hay kết quả “v47/0,3 ms” từ tài liệu chưa kiểm chứng làm bằng chứng.

## 1. Truy vấn đã chạy

Đã chạy các truy vấn web bằng `web_search` (mỗi truy vấn có `depth=2`), gồm:

- EN: `Roblox Fish Fight SLAP fishing meter bot timing bar green zone needle auto press latency compensation`
- EN: `timing bar skill check rhythm game prediction bouncing needle frame quantized observations latency compensation`
- EN: `piecewise linear bouncing motion prediction from frame quantized measurements change point detection latency estimation jitter`
- EN: `Windows DwmFlush screen capture SendInput high resolution waitable timer precise input timing`
- VI: `Roblox Fish Fight SLAP bot thanh kim vùng xanh độ trễ tiếng Việt`
- PT: `Roblox Fish Fight SLAP bot barra verde aguja latencia português`
- ES: `Roblox Fish Fight SLAP bot barra verde aguja latencia español`
- RU: `Roblox Fish Fight SLAP бот полоса игла зеленая зона задержка`
- EN/GitHub: `site:github.com Roblox Fish Fight auto press meter needle Python`
- EN: `site:github.com fishing perfect cast bot screen capture latency compensation`
- ID: `Roblox Fish Fight bot thanh kim xanh auto press latensi Indonesia`
- ZH: `Roblox Fish Fight 自动按键 绿色 区域 延迟 針`
- EN: `optimal prediction triangle wave bouncing motion quantized frame observations linear segments`
- EN: `latency estimation compensation input delay frame capture machine learning Marzullo soft box`
- EN: `timing under jitter frame quantized input event prediction uncertainty normal distribution`
- EN: `Microsoft CreateWaitableTimerEx CREATE_WAITABLE_TIMER_HIGH_RESOLUTION SendInput documentation`

Kết quả tìm kiếm theo các ngôn ngữ trên chủ yếu trả về hướng dẫn chơi, macro Fishing/Fisch khác nhau, hoặc nội dung không liên quan; không tìm thấy source/exe FishFight v6 trên web. Các kết quả này chỉ dùng để đối chiếu thiết kế, không phải bằng chứng chạy trò chơi thật.

## 2. Nguồn đã đọc và kết luận áp dụng

| Nguồn (ngày truy cập 2026-12-29) | Phát hiện hữu ích | Giới hạn / quyết định port |
|---|---|---|
| [Blox Fruits Wiki — Fish Fights](https://blox-fruits.fandom.com/wiki/Fish_Fights) (web_search id=1) | Thanh đo có vùng xanh; bấm đúng thời điểm tăng xác suất đánh/critical; thanh nhanh hơn và vùng xanh nhỏ hơn khi trận tiến triển. | Xác nhận mô hình thử nghiệm: tốc độ và độ rộng vùng thay đổi theo lượt; không suy ra hằng số từ wiki. |
| [Pro Game Guides — Fish Fights guide](https://progameguides.com/roblox/blox-fruits-fish-fights-minigame-guide-location-how-to-play/) (id=3 và id=4 ở truy vấn VI) | Nút Slap; xanh = critical, vàng = basic, đỏ = miss; có bộ đếm thời gian tự bấm nếu không bấm. | Cần cổng “không bấm” và giới hạn 7 giây trong harness; không coi mọi vị trí ngoài xanh đều như nhau. |
| [Deltia’s Gaming — Fish Fights](https://deltiasgaming.com/roblox-fish-fights-minigame-in-blox-fruits-everything-to-know/) (id=5) | Xác nhận UI thanh, vùng màu và nút Slap. | Ảnh/UI tham chiếu chỉ; detector vẫn phải đo trên bench khóa. |
| [dragonballls/Fishing-Macro — PR #1](https://github.com/dragonballls/Fishing-Macro/pull/1) và source clone commit `f8d94154cb81fb63656379315d6c535be9016d8e` | Macro đọc vùng màn hình đã calibrate, mặc định dry-run; `VelocityEstimator` dùng LS cửa sổ ngắn thay vì finite difference; controller chiếu trạng thái về phía trước theo latency. PR nêu rõ test synthetic không chứng minh capture Windows/Roblox thật. | Chỉ áp dụng nguyên tắc estimator/latency và an toàn; **không copy** controller double-integrator của Fishing vì FishFight là sóng tam giác một lần bấm. |
| [Axeey/tidecast](https://github.com/Axeey/tidecast) commit `4381349a7b06f07249e3385aac6e7cf395616cec` | External screen-vision + `SendInput`, không đọc memory/inject; predictive PD có xử lý glitch/occlusion. | Khác bài toán điều khiển liên tục; không dùng PD làm bộ lập kế hoạch FishFight. |
| [Filhao2019/Fisch-AFK-macro](https://github.com/Filhao2019/Fisch-AFK-macro) commit `077419ed62d4de37849714c78a1e7d4b00922add` | `RELEASE_LEAD` ban đầu được đo lại sau mỗi cast; `SwingTimer` nội suy thời điểm qua các mức và `Rising` dùng slope có giảm nhiễu; có cảnh báo macro có thể bị khóa tài khoản. | Ý tưởng hữu ích: học độ trễ từ phản hồi thật, nội suy qua khung, nhưng không áp dụng hằng số hoặc cơ chế Fishing. |
| [Hafizhvito/Auto-Fishing-Beta](https://github.com/Hafizhvito/Auto-Fishing-Beta) commit `37bb2f9dc3467b33cf3b64fe17880f9bb291deff` | PD có adaptive deadband, phát hiện sharp bounce để đổi alpha nhanh; tài liệu yêu cầu kiểm thử Windows thật. | Chỉ dùng làm gợi ý xử lý nhiễu/bounce; model FishFight vẫn là unfolding + frame clock. |
| [Motion signals with velocity jumps — quantized position data](https://pure.tue.nl/ws/files/124547916/RA_L_2018_Velocity_estimation_of_motion_signals_with_velocity_jumps_employing_only_quantized_position_data.pdf) (web_search id=1) | Bài báo về ước lượng vận tốc từ dữ liệu vị trí đã lượng tử, adaptive window và phát hiện jump khi sai lệch dự đoán vượt ngưỡng. | Hỗ trợ nguyên tắc robust fit/change-point; không sao chép threshold vì bench đã có mô hình bounce cụ thể. |
| [MOSUM — piecewise linear change point detection](https://arxiv.org/abs/2208.04900) (id=2) | MOSUM phát hiện nhiều change point trên tín hiệu piecewise linear, độ phức tạp O(n). | Tham khảo cho phát hiện đổi tốc độ; không cần thay mô hình triangle đã khóa bằng MOSUM. |
| [INRIA — spatial jitter from asynchronous input/output](https://inria.hal.science/hal-02919191v1/document) (id=1) | Input/output bất đồng bộ tạo jitter ngay cả khi mô hình và nhiễu lý tưởng; cần tính độ trễ theo đơn vị thời gian. | Cần biểu diễn bất định về registration frame và jitter, không chỉ dùng trung bình trễ. |
| [Microsoft Learn — CreateWaitableTimerExW](https://learn.microsoft.com/en-us/windows/win32/api/synchapi/nf-synchapi-createwaitabletimerexw) (id=1) | `CREATE_WAITABLE_TIMER_HIGH_RESOLUTION` dành cho thời gian quan trọng, hỗ trợ Windows 10 1803+; hàm có fallback khi tạo timer thất bại. | C Windows có thể dùng high-resolution waitable timer kèm fallback; **không cam kết** deadline chính xác tuyệt đối. |
| [Microsoft Learn — DwmFlush](https://learn.microsoft.com/en-us/windows/win32/api/dwmapi/nf-dwmapi-dwmflush) (id=5) | Chờ các thay đổi DirectX của ứng dụng gọi được vẽ; tài liệu nói không flush toàn bộ session rendering batch. | Không coi `DwmFlush` là bảo chứng vsync/Roblox; cần đo trên máy thật. |
| [tobylo/auto-clicker PR #130](https://github.com/tobylo/auto-clicker/pull/130) (id=1) | Ví dụ triển khai high-resolution waitable timer và `SendInput`; có kiểm tra lỗi timer và cleanup. | Chỉ là tham khảo kỹ thuật Windows; không copy mã hoặc coi số đo PR là kết quả của dự án này. |

## 3. Kết luận thiết kế cho port C

1. **Mô hình chuyển động:** giữ triangle wave trong `[0.012, 0.988]`, unfold thành đường thẳng `q(t)=a+b*t`, fit bền và dự đoán qua các lần nảy. Không dùng finite difference thô giữa hai ảnh.
2. **Khung hình:** tách sự kiện khung khỏi lần chụp. Gom các lần đọc cùng một khung; giữ bracket `(t_prev,t_first]`; ước lượng chu kỳ, pha và offset trên trục chụp. Không suy ra chuyển động mới từ pixel lặp lại.
3. **Độ trễ:** mỗi cú bấm cho một khoảng hoặc hỗn hợp khoảng theo giả thuyết chu kỳ; dùng posterior có outlier floor và quên theo tuổi. Một khoảng lẻ không được thay đổi ngay estimate; cần hai khoảng mới nhất quán để re-lock.
4. **Lập kế hoạch:** đánh giá xác suất vị trí đã đăng ký nằm trong vùng xanh theo frame, lead, jitter và sai số fit; không dùng một lead cố định. Tuổi lượt phải là `t_rel=t-t0`, không dùng đồng hồ tuyệt đối.
5. **Windows:** monotonic clock; high-resolution waitable timer có fallback; chỉ `SendInput`, kiểm tra focus và kết quả gửi; dry-run mặc định; không đọc/ghi memory game, không hook, không inject.
6. **Kiểm chứng:** mọi ngưỡng và kết quả phải đến từ bench khóa, smoke test và chạy lại trên Windows/Roblox thật. Nghiên cứu web không thay thế các bằng chứng đó.

## 4. Nguồn đã loại khỏi port

- `FishFight_Final.bat`: chứa C# dùng `keybd_event`/`mouse_event`, không đáp ứng quy tắc `SendInput` của nhánh này; không dùng.
- `BO_KIEM_v6.zip`: harness C# cũ, không phải source v6 đã khôi phục.
- `fishbot_lite/bot/agent.py` trong environment tar: bản Adaptive v2 khác, có CV/CA và persistence; chưa được bench khóa xác nhận, không trộn vào bản locked.
- Các macro Fishing/Fisch và các bài viết quảng cáo bot: khác game/model, chỉ dùng để đối chiếu nguyên tắc.

## 5. Nhật ký clone nguồn tham khảo

Đã clone shallow vào `/tmp` (không đưa vào Git) và ghi commit:

- `dragonballls/Fishing-Macro`: `f8d94154cb81fb63656379315d6c535be9016d8e`
- `Axeey/tidecast`: `4381349a7b06f07249e3385aac6e7cf395616cec`
- `Filhao2019/Fisch-AFK-macro`: `077419ed62d4de37849714c78a1e7d4b00922add`
- `Hafizhvito/Auto-Fishing-Beta`: `37bb2f9dc3467b33cf3b64fe17880f9bb291deff`

Kết luận trên đã được chốt trước khi bắt đầu port C; không thay đổi bench để phù hợp kết quả.
