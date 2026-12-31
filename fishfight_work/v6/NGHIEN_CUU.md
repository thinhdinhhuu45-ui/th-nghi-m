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

## 6. Lượt tra cứu bổ sung bắt buộc — 2026-12-29 UTC

Đây là lượt tra cứu một lần, không mở giai đoạn nghiên cứu thứ hai. Các truy vấn sau được chạy bằng `web_search` với `depth=2`; nguồn trang được fetch riêng khi cần.

| Ngôn ngữ/kênh | Truy vấn |
|---|---|
| EN | `Fish Fight SLAP Roblox bot auto press screen capture latency compensation` |
| EN | `Roblox skill check bar green zone auto click bot timing prediction GitHub` |
| EN | `Roblox fishing minigame perfect cast bot screen reading latency compensation` |
| EN | `robot skill check timing bar prediction quantized frame latency paper` |
| EN | `Roblox Fish Fight bot auto press latency screen capture video forum` |
| VI | `bot Fish Fight thanh kim tự bấm độ trễ đọc màn hình GitHub` |
| ID | `bot Fish Fight auto click latensi baca layar GitHub` |
| PT | `bot Fish Fight auto clique latência leitura tela GitHub` |
| ES | `bot Fish Fight auto clic latencia lectura pantalla GitHub` |
| RU | `бот Fish Fight авто нажатие задержка чтение экрана GitHub` |
| EN/GitHub | `"Fish Fight" "SLAP" bot GitHub Roblox`; `"Fish Fight" "auto click" Roblox bot` |
| EN/GitHub | `site:github.com Roblox "green zone" needle timing bar bot`; `site:github.com Roblox "timing bar" latency auto click` |
| Cộng đồng/video | `site:reddit.com/r/roblox "Fish Fight" bot auto click`; `site:devforum.roblox.com skill check bar auto click screen prediction`; `YouTube Roblox Fish Fight SLAP auto click bot` |
| Toán/kỹ thuật | `triangle wave unfolding robust fitting quantized position measurements latency compensation`; `Marzullo interval latency estimation frame quantized input jitter skill check`; `particle filter bouncing ball triangle wave prediction latency skill check` |

### Bảng so sánh ứng viên

| Ứng viên/nguồn | Điều có thể áp dụng | Điều không được suy ra | Quyết định |
|---|---|---|---|
| [Scrooms-Macro](https://github.com/kellantk/Scrooms-Macro), commit `115292971a0f7734621551071c71a02b6d921687` | Fit pha/vận tốc bền, đọc ảnh kim dừng để auto-tune latency; source MIT đã lưu trong repo. | Không suy ra FishFight đang quay tròn hoặc dùng hằng số của game khác. | Ứng viên cần bench gốc/holdout/ảnh thật; chưa đưa vào code. |
| [Slayers-2 AutoFish](https://github.com/GooseWithTheStories/Slayers-2-fishing-farm), commit `cb44148c07cabeee8ea0d2b79fcb017d320f3077` | Fit cả quỹ đạo, bù latency và lệnh còn trong flight. | Plant của Fisch không phải kim triangle một lần bấm; 88% thực tế không phải trần FishFight. Không thấy LICENSE trong tree đã tải. | Không copy controller/hằng số; snapshot chỉ để review, chưa bench. |
| [SCM Macro](https://github.com/longerhumid/scm-macro), commit `77b4c0da6dd708461b3b94ceefa5d51f734edc0a` | Timing bar và đo phản hồi sau bấm. | Không có source kiểm cài đặt; license proprietary. | Loại khỏi port. |
| [SkillSnap](https://github.com/brageat/skillsnap) | Ý tưởng đo tốc độ thanh và press ahead. | Repo trả 404 khi kiểm; không có source để xác minh. | Loại khỏi port. |
| Các kết quả executor/inject trong tìm kiếm (ví dụ `Sxowy/fish`, `devzfishit/fishit`) | Không dùng làm ứng viên hợp lệ. | Không suy ra độ chính xác hoặc tính an toàn từ README/tuyên bố. | Loại theo yêu cầu. |
| [Quantized-position velocity estimation](https://pmc.ncbi.nlm.nih.gov/articles/PMC13766161/) | Gợi ý estimator cho phép đo vị trí lượng tử. | Không áp dụng trực tiếp khi đã unfold triangle; không copy ngưỡng. | Chỉ là hướng so sánh estimator; chưa dùng trong code. |
| [Triangle wave](https://en.wikipedia.org/wiki/Triangle_wave) | Biểu diễn sóng tam giác dùng để unfold. | Không chứng minh thắng bench FishFight. | Nguyên tắc toán học, chưa thay model hiện tại. |
| [Latency-aware skill selection/timing](https://arxiv.org/abs/2611.07964) | Gợi ý bài toán chọn thời điểm có latency. | Không chứng minh controller FishFight. | Chưa dùng. |
| [Marzullo sensor fusion](https://www.csl.sri.com/~rushby/papers/sensors.pdf) | Giao khoảng có chứng minh sound khi giả thuyết lỗi được thỏa. | Không thay posterior locked nếu giả thuyết lỗi không đúng. | Chưa dùng. |

### Ứng viên đã thử và trạng thái kiểm

- Đã khảo sát source của Scrooms-Macro và Slayers-2 AutoFish, lưu tại `fishfight_work/research/candidates/` kèm metadata và license.
- Đã loại SCM Macro/SkillSnap vì không có source kiểm chứng; loại executor/inject theo yêu cầu.
- Chưa có ứng viên ngoài locked agent nào được đưa vào code. Trước khi một ý tưởng được áp dụng bắt buộc phải chạy bench gốc nguyên bản, holdout không dùng để tune và ảnh thật; nếu không có reference thì dùng ca đáp số đã biết/mô phỏng có lời giải kín.
- Không tin tuyên bố “100%”; không dùng kết quả Linux mô phỏng làm bằng chứng Windows/Roblox thật.

### Điểm dừng

Truy vấn mới chủ yếu lặp lại các ứng viên trên hoặc trả về game khác; không còn ứng viên mới có bằng chứng source phù hợp. Lượt nghiên cứu này chốt tại đây; không mở giai đoạn thứ hai. Việc kiểm bench của ứng viên, nếu cần, là kiểm chứng triển khai chứ không phải tìm kiếm thêm.

## 7. Ảnh nghiệm thu THÊM từ máy thật — 2026-12-30 UTC

Nguồn do người dùng bổ sung: Google Drive folder `08_anh_may_that`, ID `15uv1dNzYn8JnIXXtd97sv94Aq0ZYbbYD`. Đã sao chép nguyên bản vào `v6/data/machine_real/`: ảnh gốc 1920×1200, ảnh crop thanh, `MAY_THAT_gt.json` và `GHI_CHU.md`.

- Ảnh chụp Windows 11, Roblox cửa sổ phóng to, Blox Fruits / Sharkman Master / SLAP; đây là MỘT khung hình, không phải bằng chứng chơi thật, tốc độ khung, độ trễ hay trần C1–C5.
- GT có `zone_flags=["est","ok"]`: mép trên vùng xanh bị kim che và được ước lượng theo đối xứng. Khi đối chiếu đã giữ cờ che/ước lượng; không báo nhầm là lỗi chỉ vì mép bị che.
- Chạy thêm `v6/tools/machine_real_eval.py` với `build/vision_v6_test`: ảnh gốc và ảnh crop đều `ok=true` (`2/2`), bench unchanged. Ảnh gốc: thanh `x=1517..1565`, `y=310..930`, kim `y=562.009521`, `needle_pos=0.406466961`; vùng xanh `zlo=0.406451613`, `zhi=0.578204751`. Log: `logs_v6/machine_real_acceptance.json` và `.log`.
- Đây chỉ là nghiệm thu vision thêm trên ảnh thật; chưa suy ra hit rate, Windows/Roblox runtime proof hoặc MAX.

## 8. Thí nghiệm timing bổ sung — 2026-12-30 UTC

Các harness mới chỉ gọi nguyên `physics_sim`; không sửa bench hoặc ngưỡng test. `paired_two_eval.py` dùng luồng ngẫu nhiên độc lập với chính sách để so sánh hai binary trên cùng quan sát, nhưng không thay thế bench gốc và holdout.

| Ứng viên | Kết quả đo | Quyết định |
|---|---|---|
| `FF_REQUIRE_RESOLVED_LOCK` + m6 | G4 gốc `4795/4800`; G3b seeds 1–4 đều pass (`4,4,5,3`); sub `1594/1600`, fps `1674/1680` | Không chọn vì fps/sub thua locked `1595/1600`, `1677/1680`; full-grid chạy dở đã dừng, không dùng log partial. |
| Giảm `FF_MIN_SPAN` xuống 0.35 s | G4 gốc: locked `4781`, m6 `4778`, resolved `4788` | Loại: bấm sớm làm tăng miss. |
| `FF_AMBIG_FEEDBACK=1` | G4 gốc `4793/4800`, bằng m6 baseline | Không cải thiện; giữ như diagnostic. |
| `FF_TAU_CLAMP=1` | G4 gốc m6 `4793/4800` | Không cải thiện. |
| Giữ `dt_cap` giữa các round | Paired G4 trùng hoàn toàn outcome với m6 baseline (`4798/4800` mỗi bên) | Không có lợi đo được. |
| `FF_RELOCK_CONFIRM=3` | Paired G4 `4799/4800`, nhưng G4 gốc chỉ `4791/4800` | Loại theo bench gốc; không chọn theo paired. |
| `FF_STRICT_NARROW=1` (`v>1.3`, nửa vùng `<0.04`, unresolved lock) | Same-source A/B: G4 gốc default `4793`, strict `4794/4800`; sub default `1594`, strict `1593/1600`; fps cả hai `1677/1680`; paired default `4798`, strict `4799/4800` | Không chọn: strict thua một vòng ở `sub` so với default và locked `1595/1600`; chưa chạy full-grid/holdout. |
| `FF_RELOCK_CONFIRM=3` + strict narrow | Paired G4 `4799/4800`, nhưng G4 gốc `4791/4800` | Loại. |
| Tăng ngưỡng `need` sớm / giảm span có exception | Paired không cải thiện (`4795–4798/4800` tùy biến thể) | Loại. |
| Frame uncertainty 2/5/10 ms | Các job G4 bị dừng do quá tải; không có JSON cuối, không dùng làm bằng chứng | Chưa kết luận; không tái chạy cùng lúc nhiều job. |

Các miss paired G4 của locked/m6 tập trung ở round 4 và mode `drops`; đây là gợi ý để kiểm tra planner, không phải bằng chứng về game thật.

### Kiểm tra harness paired và planner state

- `physics_sim.run_cell` dùng một `random.Random(seed)` cho toàn bộ match/scenario, zone, capture, observation, press và feedback. Khi thời điểm bấm đổi, các lượt draw sau đó có thể đổi theo. `paired_two_eval.py` cố ý dùng các stream deterministic tách biệt theo `match/scenario/capture/observation/zone/press/feedback`, và precompute cùng capture/observation cho hai agent; mỗi policy nhận cùng press/feedback stream. Đây là diagnostic mới, không phải replay nguyên bản hay holdout.
- Trace planner trên cell seed 3/R60/tau27.5 cho thấy strict đổi planner type từ `1` sang `3` tại match 2/round 4, `v=1.625587`, nửa vùng `0.031357`; điều này xác nhận macro được kích hoạt ở vùng hẹp. Sau lần bấm khác nhau, stream gốc tách nhau, nên không dùng các hàng trace sau đó để suy ra cải thiện.
- `fftest_experiment_m6_012_010` và các binary `*_trace` cũ là snapshot, không có đầy đủ protocol `D/X/Y` của source hiện tại. Một lần chạy trace với binary cũ bị treo chờ protocol và đã dừng; không dùng nó làm baseline cho kết luận mới. Baseline và strict cuối cùng được build từ cùng source/flags và kiểm SHA.
- Không có holdout, ceiling proof, Windows/Roblox runtime proof hoặc hai EXE đạt MAX.

## 9. Kiểm chứng restoration và v3R2 độc lập — 2026-12-29 UTC

- Đã build lại archived v3R2 từ `/tmp/v3r2_verify/src/fishfight_v3R2.c` với `gcc -std=gnu99 -O2 -DFF_TEST`; smoke và original bench đều pass. Development G4 seeds `1–4`, `10` match/cell: `4785/4800 = 99.6875%`, no-press `0`, oracle `4800/4800`, CPU `57.835 µs/update`, bench unchanged (`logs_v6/v3r2_g4_dev_verify.json`). Đây là kết quả độc lập của archived agent, không phải kết quả v6 production hay holdout.
- Đã chạy cùng development speed ranges seeds `1,2`, `2400` rounds/range với v3R2 và bản tạm tắt một fast-leg freshness rule. V3R2/no-speed: `v0=0.55–1.0` `2386/2400` mỗi bên; `1.0–1.5` `2348/2400` so với `2342/2400` (no-press `0` so với `10`); `1.4–2.0` `2304/2400` so với `2252/2400` (no-press `7` so với `79`). Locked v6 trên cùng runner tùy biến đạt lần lượt `2396`, `2375`, `2308` hit; no-press `0`. Đây là diagnostic speed-range tùy biến, không phải original-bench hay holdout evidence; không dùng để chọn policy và không port rule vào v6.
- Audit source thật so với backup đã xác nhận các thay đổi cast/`dpi_done` còn tồn tại trong working tree. Đã sửa harness `vision_v6_test_api` để nhận protocol `vis <list>` và thêm mode `agent` cho `agent_api_test` nhằm kiểm tra đúng wrapper `V6Agent`; cả hai harness được đưa vào `build_v6.sh`.
- Sanitizer full vision ban đầu phát hiện heap-buffer-overflow ở flank và leak trên candidate fail. Đã clamp coordinates theo Python reference và đăng ký pointer helper vào tracker. Sau sửa, full 181 ảnh pass ASan/UBSan/LeakSanitizer exit `0`; G1 `8/8`, G2 `87/96`, real original/crop `2/2`, semantic khác biệt giữa hai harness `0`.
- Final PE hashes sau sửa bộ nhớ: MAX `2e16ff27021adfdd0133bf23ef6ee8566b964c821927bef51e517b18e38d5167`; practical `c35381add98898a0b9c4fb443b1517eb99f2f64d0e1d0f206a55761ff154b704`; cả hai `668160` byte. Static checks pass nhưng không suy ra Windows/Roblox runtime, C1–C5, holdout hoặc ceiling.
