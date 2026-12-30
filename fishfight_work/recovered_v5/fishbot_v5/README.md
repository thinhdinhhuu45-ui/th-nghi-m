# FishFight bot v3 — bản TỰ BẤM (mạnh nhất)

1 file `FishFight_Bot_v3.exe`, không cài gì thêm. Nó đọc màn hình, dự báo lúc kim vào **giữa** vùng xanh và **tự bấm SPACE** đúng lúc.

1. Tải exe về bất kỳ thư mục nào, đúp chuột. (Đang BẬT sẵn.)
2. Roblox ở chế độ **cửa sổ hoặc borderless** (fullscreen độc quyền chụp ra ảnh đen → bot báo và không bấm). Bấm vào cửa sổ Roblox cho nó ở trước mặt.
3. Câu cá bình thường. Bot chỉ bấm khi cửa sổ Roblox đang ở trước mặt.
4. **F10** tắt/bật · **F12** thoát.

Mỗi lần bấm, console in: `Luot N: BAM +0.83s | kim dung 0.512 -> TRUNG | lech tam +4 ms | tre 38 ms | tong 3/3`.
Độ trễ máy bạn (`tre`) tự học sau mỗi lần bấm (lọc Kalman) và lưu vào `FishFight_tau.txt` cạnh exe — lần sau mở lên là có sẵn.
Thoát (F12) in `TONG KET` (bấm/trúng, lệch tâm trung vị) và `TAI NGUYEN` (fps đo được, ms/khung, RAM). Log đầy đủ: `FishFight_log.txt`.

Chạy `FishFight_Bot_v3.exe dry` = chỉ đo và in, không bấm (để thử trước).

## Số liệu (bench khoá, cùng seed — `DESIGN.md` §3, `logs/ab_v3.log`)

| | hit % |
|---|---|
| v2 FishFight.exe (bản tự bấm trước) | 99,44 % |
| **v3 FishFight_Bot_v3.exe** | **99,65 %** (4800 lượt), fps 30–500 Hz 99,70 %, fps tụt giữa lượt 98,33 % (v2 97,12) |
| Python a82 (tham chiếu, 15× chậm hơn) | 99,83 % |

Ảnh thật 8/8, ảnh nhiễu 0/77 báo nhầm, đo 1 khung 0,2 ms, kim chính xác 0,02 px.

## Kiểm tra lại (dev)

```
python3 tests/run_all.py            # biên dịch, phủ module, an toàn (chỉ SendInput), ảnh thật, dưới-pixel, mô phỏng, hash bench (~2 phút)
python3 tools/ab_bench.py c bin=/home/user/.cache/fftest3 grid=g4 seeds=1,2,3,4     # A/B đầy đủ (~25 s)
```
Build: `gcc -O2 -DFF_TEST src/fishfight.c -o fftest -lm` (harness Linux) ·
`zig cc -target x86_64-windows-gnu -O2 -s src/fishfight.c -o FishFight_Bot_v3.exe -lgdi32 -luser32 -lwinmm -lkernel32`.
`src/variants/fishfight_cue.c` = biến thể "báo nhịp, người bấm" (không dùng). Chi tiết thiết kế, A/B, giới hạn: `DESIGN.md`.

Checksum: `sha256sum FishFight_Bot_v3.exe` = f2a95006989addf40d365f50b8f432649ed8d550523c33d172def0955233fef9 (79360 bytes).
