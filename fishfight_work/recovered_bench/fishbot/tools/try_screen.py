"""Chạy thử bot trên màn hình thật. MẶC ĐỊNH DRY-RUN: KHÔNG bấm phím, chỉ in ra lúc nào nó sẽ bấm.

Cách dùng:
  python tools/try_screen.py LEFT TOP WIDTH HEIGHT [--rounds N] [--hz 120] [--key space]
    LEFT TOP WIDTH HEIGHT : vùng chụp lấy từ tools/find_bar.py
    --rounds N            : số lượt theo dõi rồi dừng (mặc định 10; Ctrl+C để dừng sớm)
    --hz 120              : nhịp đọc mong muốn (thực tế bị giới hạn bởi tốc độ detect ~10-15 ms/khung)
    --key space           : BẤM PHÍM THẬT bằng pydirectinput (pip install pydirectinput). Tự chịu trách nhiệm.
  python tools/try_screen.py --image anh.png   : kiểm tra đường ống với ảnh tĩnh (kim không chạy nên sẽ không bấm)

Tự động: chờ đến khi thấy thanh đo -> chạy một lượt -> chờ thanh biến mất -> chờ lượt sau.
Cách nhau > 8 giây coi là trận mới (reset bộ đếm lượt, giữ nguyên trễ đã học).
Chưa chạy thử trên Windows thật — chỉ kiểm tra với ảnh tĩnh.
"""
import sys, os, time, argparse
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__))); sys.path.insert(0, ROOT)
import numpy as np, cv2
from bot.vision import detect
from bot.runtime import Runtime


def make_grab(region):
    import mss
    sct = mss.mss(); reg = dict(left=region[0], top=region[1], width=region[2], height=region[3])
    def grab(): return cv2.cvtColor(np.asarray(sct.grab(reg)), cv2.COLOR_BGRA2BGR)
    return grab


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('region', nargs='*', type=int)
    ap.add_argument('--rounds', type=int, default=10); ap.add_argument('--hz', type=float, default=120.0)
    ap.add_argument('--key', default=None); ap.add_argument('--image', default=None)
    ap.add_argument('--timeout', type=float, default=7.0)
    a = ap.parse_args()
    if a.image:
        img = cv2.imread(a.image, cv2.IMREAD_COLOR)
        if img is None: print('[LOI] khong doc duoc anh', a.image); sys.exit(1)
        grab = lambda: img; a.timeout = min(a.timeout, 2.0)
        print('[che do anh tinh] %s %dx%d — chi kiem tra duong ong, se khong bam' % (a.image, img.shape[1], img.shape[0]))
    else:
        if len(a.region) != 4: print(__doc__); sys.exit(1)
        try: grab = make_grab(a.region)
        except ImportError: print('[LOI] Thieu thu vien mss. Chay: pip install mss'); sys.exit(1)
    press = None
    if a.key:
        try: import pydirectinput
        except ImportError: print('[LOI] --key can pydirectinput: pip install pydirectinput'); sys.exit(1)
        key = a.key
        def press(): pydirectinput.press(key)
        print('!!! BAM PHIM THAT: "%s" (pydirectinput). Ctrl+C de dung.' % key)
    else:
        print('DRY-RUN: khong bam phim, chi in thoi diem se bam.')
    rt = Runtime(grab, press=press, read_hz=a.hz, dry_run=(press is None))
    print('Dang cho thanh do xuat hien ... (Ctrl+C de dung)')
    n_round = 0; t_last_end = None; hits = 0; n_fb = 0
    try:
        while n_round < a.rounds:
            # chờ thanh đo xuất hiện
            while True:
                d = detect(grab(), prev_box=rt.prev_box)
                if d.get('found'): break
                time.sleep(0.02)
            if t_last_end is not None and time.perf_counter() - t_last_end > 8.0:
                rt.agent.start_match(); print('--- tran moi ---')
            t_start = time.perf_counter(); n_round += 1
            res = rt.play_round(timeout_s=a.timeout)
            dt = time.perf_counter() - t_start
            if res is None: print('luot %d: khong thay thanh' % n_round); continue
            if res['pressed']:
                msg = 'BAM luc +%.3f s' % (res['ts'] - t_start)
                if res['p_reg'] is not None:
                    n_fb += 1; z = rt.zone
                    inside = (z is not None and z[0] <= res['p_reg'] <= z[1])
                    hits += bool(inside)
                    msg += ' | kim dung lai o %.3f, vung xanh %.3f..%.3f -> %s' % (res['p_reg'], z[0] if z else -1, z[1] if z else -1, 'TRUNG' if inside else 'TRUOT')
                else:
                    msg += ' | khong doc duoc kim sau khi bam (khong co phan hoi)'
            else:
                msg = 'KHONG BAM (het %.1f s)' % a.timeout
            tau = rt.agent.tau_hat_ms
            print('luot %d: %s | tre uoc luong %s | %.1f s' % (n_round, msg, ('%.1f ms' % tau) if tau is not None else '-', dt))
            if a.image: break
            # chờ thanh biến mất (tránh tính lại cùng một lượt)
            t_gone = None
            while True:
                d = detect(grab(), prev_box=rt.prev_box)
                if not d.get('found'):
                    if t_gone is None: t_gone = time.perf_counter()
                    elif time.perf_counter() - t_gone > 0.4: break
                else: t_gone = None
                time.sleep(0.03)
            t_last_end = time.perf_counter()
    except KeyboardInterrupt:
        print('\nDung.')
    print('Tong: %d luot, %d co phan hoi, %d trung | tre uoc luong cuoi: %s' % (n_round, n_fb, hits, ('%.1f ms' % rt.agent.tau_hat_ms) if rt.agent.tau_hat_ms is not None else '-'))


if __name__ == '__main__':
    main()
