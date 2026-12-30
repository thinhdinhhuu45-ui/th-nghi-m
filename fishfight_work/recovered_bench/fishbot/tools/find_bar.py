"""Tìm thanh đo trên màn hình và in ra VÙNG CHỤP (left top width height) để dùng với tools/try_screen.py.

Cách dùng:
  python tools/find_bar.py            # chụp toàn màn hình sau 3 giây (cần: pip install mss) khi thanh đo đang hiện
  python tools/find_bar.py anh.png    # hoặc dùng một ảnh chụp màn hình có sẵn
Luôn lưu bar_found.png (vùng tìm được, có vẽ khung/kim/mép xanh) để bạn kiểm tra bằng mắt.
Chưa chạy thử trên Windows thật — chỉ kiểm tra với ảnh tĩnh.
"""
import sys, os, time
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__))); sys.path.insert(0, ROOT)
import numpy as np, cv2
from bot.vision import detect


def grab_screen():
    try:
        import mss
    except ImportError:
        print('[LOI] Thieu thu vien mss. Chay: pip install mss   (hoac truyen duong dan anh chup man hinh)'); sys.exit(1)
    with mss.mss() as sct:
        mon = sct.monitors[1]                                  # màn hình chính
        img = cv2.cvtColor(np.asarray(sct.grab(mon)), cv2.COLOR_BGRA2BGR)
        return img, int(mon['left']), int(mon['top'])


def main():
    if len(sys.argv) > 1:
        img = cv2.imread(sys.argv[1], cv2.IMREAD_COLOR); ox = oy = 0
        if img is None: print('[LOI] Khong doc duoc anh', sys.argv[1]); sys.exit(1)
    else:
        print('Chuyen sang cua so game, de thanh do dang hien. Chup sau 3 giay ...')
        for k in (3, 2, 1): print('  %d' % k); time.sleep(1.0)
        img, ox, oy = grab_screen()
    H, W = img.shape[:2]
    detect(img)                                               # lần đầu chậm (khởi tạo): không tính
    t0 = time.perf_counter(); d = detect(img); dt_full = time.perf_counter() - t0
    if not d.get('found'):
        cv2.imwrite('bar_search.png', img)
        print('[KHONG THAY] Khong tim duoc thanh do trong anh %dx%d (da luu bar_search.png de ban xem lai).' % (W, H))
        print('  - Thanh do phai dang hien ro, khong bi che; thu lai khi dang trong luot cau ca.')
        print('  - Neu dung nhieu man hinh: chup man hinh dang chay game (hien chi chup man hinh chinh).')
        sys.exit(2)
    x0, x1, y0, y1 = d['bar_x0'], d['bar_x1'], d['bar_y0'], d['bar_y1']
    bw, bh = x1 - x0 + 1, y1 - y0 + 1
    # vùng chụp: rộng gấp ~4 lần thanh (tối thiểu 120 px), cao thêm 20 % mỗi đầu
    rw = int(max(4*bw, 120)); rh = int(bh*1.4)
    L = int(max(0, round(0.5*(x0 + x1) - rw/2))); T = int(max(0, round(y0 - 0.2*bh)))
    rw = int(min(rw, W - L)); rh = int(min(rh, H - T))
    # tốc độ đọc dự kiến với vùng này
    sub = np.ascontiguousarray(img[T:T + rh, L:L + rw])
    r1 = detect(sub); ts = []
    if r1.get('found'):
        box = (r1['bar_x0'], r1['bar_x1'], r1['bar_y0'], r1['bar_y1'])
        for _ in range(5):
            a = time.perf_counter(); detect(sub, prev_box=box); ts.append(time.perf_counter() - a)
    dt_roi = sorted(ts)[len(ts)//2] if ts else None
    print('TIM THAY thanh do: khung px x[%d..%d] y[%d..%d] (rong %d, cao %d), do tin cay %.2f' % (x0, x1, y0, y1, bw, bh, d['conf']))
    print('  kim o %.3f | vung xanh %.3f..%.3f (0 = dinh thanh, 1 = day thanh)' % (d['needle_pos'], d['zone_lo'], d['zone_hi']))
    print('  thoi gian doc: toan man hinh %.0f ms, vung chup %s' % (1000*dt_full, ('%.0f ms (~%d khung/giay)' % (1000*dt_roi, int(1/dt_roi))) if dt_roi else 'khong do duoc'))
    print()
    print('VUNG CHUP (toa do man hinh): left=%d top=%d width=%d height=%d' % (L + ox, T + oy, rw, rh))
    print('Chay thu (khong bam phim):   python tools/try_screen.py %d %d %d %d' % (L + ox, T + oy, rw, rh))
    vis = img.copy()
    cv2.rectangle(vis, (L, T), (L + rw - 1, T + rh - 1), (255, 0, 0), 2)
    cv2.rectangle(vis, (int(x0), int(y0)), (int(x1), int(y1)), (0, 255, 255), 1)
    cv2.line(vis, (int(x0) - 6, int(d['needle_y'])), (int(x1) + 6, int(d['needle_y'])), (0, 0, 255), 2)
    for yy in (d['zone_top'], d['zone_bot']):
        cv2.line(vis, (int(x0) - 6, int(yy)), (int(x1) + 6, int(yy)), (0, 255, 0), 1)
    crop = vis[max(0, T - 10):min(H, T + rh + 10), max(0, L - 10):min(W, L + rw + 10)]
    if crop.shape[0] < 400: crop = cv2.resize(crop, None, fx=400/crop.shape[0], fy=400/crop.shape[0], interpolation=cv2.INTER_NEAREST)
    cv2.imwrite('bar_found.png', crop)
    print('Da luu bar_found.png (khung xanh duong = vung chup, vang = thanh, do = kim, xanh la = mep vung xanh). Mo len kiem tra bang mat.')


if __name__ == '__main__':
    main()
