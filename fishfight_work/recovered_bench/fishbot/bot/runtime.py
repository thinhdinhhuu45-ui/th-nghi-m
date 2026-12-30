"""Runtime glue: screen grab -> bot.vision.detect -> bot.agent.Agent -> (dry-run) key press.

TRẠNG THÁI: KHUNG NỐI / DRY-RUN AN TOÀN. Mặc định `dry_run=True`: KHÔNG gửi phím, chỉ ghi lại thời điểm
sẽ bấm. Không tự nhúng pyautogui/pydirectinput; muốn bấm thật, người dùng tự truyền `press` và đặt
`dry_run=False` (ngoài phạm vi kiểm thử của gói này). Chưa chạy trên game thật.

  grab()  -> ảnh BGR (numpy uint8 HxWx3) của màn hình / vùng chứa thanh đo
  press() -> hành động bấm của người dùng (chỉ được gọi khi dry_run=False)

- Thời gian: Agent dùng tuổi lượt t - t0 nội bộ nên time.perf_counter() (trị tuyệt đối lớn) là an toàn.
- Vùng xanh: cập nhật LIÊN TỤC mỗi khung hợp lệ qua ZoneTracker (trung vị 5 mẫu gần nhất, bỏ khung lúc kim
  đang đè mép vùng xanh), chỉ gọi set_zone khi thay đổi > 0.002.
- Tốc độ: sau lần nhận diện đầu, detect(..., prev_box=hộp thanh) chỉ phân tích lân cận thanh (vài ms);
  mất dấu thì detect tự quét toàn khung.
- p_reg (vị trí kim lúc game ghi nhận) không quan sát trực tiếp: lấy mẫu kim trong `settle_s` giây sau khi
  bấm, dùng giá trị ổn định (2 lần đọc liên tiếp lệch < 0.004); không ổn định thì bỏ qua phản hồi.
"""
import time
from .vision import detect
from .agent import Agent


class ZoneTracker:
    """Robust running estimate of the green zone: median of the last `n` accepted readings; a reading is
    skipped when the needle lies within `guard` of either zone edge (the needle band hides the edge)."""
    def __init__(self, n=5, guard=0.03, min_change=0.002):
        self.n, self.guard, self.min_change = n, guard, min_change
        self.buf = []; self.cur = None

    def update(self, zone_lo, zone_hi, needle_pos):
        """Returns the new (lo, hi) when the filtered zone changed by more than min_change, else None."""
        lo, hi = (zone_lo, zone_hi) if zone_lo <= zone_hi else (zone_hi, zone_lo)
        if hi - lo < 0.01: return None
        if needle_pos is not None:
            # needle near an edge of the zone as currently known (or as read): the band hides the edge and the
            # reading is unreliable -> skip it
            ref = self.cur if self.cur is not None else (lo, hi)
            if min(abs(needle_pos - ref[0]), abs(needle_pos - ref[1]), abs(needle_pos - lo), abs(needle_pos - hi)) < self.guard:
                return None
        self.buf.append((lo, hi)); self.buf = self.buf[-self.n:]
        k = len(self.buf)//2
        flo = sorted(b[0] for b in self.buf)[k]; fhi = sorted(b[1] for b in self.buf)[k]
        if self.cur is None or abs(flo - self.cur[0]) > self.min_change or abs(fhi - self.cur[1]) > self.min_change:
            self.cur = (flo, fhi); return self.cur
        return None


class Runtime:
    def __init__(self, grab, press=None, read_hz=120.0, settle_s=0.6, min_conf=0.62, dry_run=True, log=print):
        self.grab, self.press_fn = grab, press
        self.period = 1.0/float(read_hz); self.settle_s = settle_s; self.min_conf = min_conf
        self.dry_run = bool(dry_run); self.log = log
        self.agent = Agent(); self.agent.start_match()
        self.zone = None; self.prev_box = None; self.n_lost = 0

    def _detect(self):
        d = detect(self.grab(), min_conf=self.min_conf, prev_box=self.prev_box)
        if d.get('found'):
            self.prev_box = (d['bar_x0'], d['bar_x1'], d['bar_y0'], d['bar_y1']); self.n_lost = 0
        else:
            self.n_lost += 1
            if self.n_lost >= 5: self.prev_box = None          # lost: next frames scan the full image
        return d

    def _press(self):
        t_press = time.perf_counter()
        if self.dry_run or self.press_fn is None:
            if self.log: self.log('[dry-run] press at %.6f (no key sent)' % t_press)
        else:
            self.press_fn()
        return t_press

    def play_round(self, timeout_s=7.0):
        """One fish-fight round: returns dict(pressed, ts, p_reg) or None if the bar was never seen."""
        ag = self.agent; ag.start_round(); self.zone = None; zt = ZoneTracker()
        t0 = time.perf_counter(); seen = False
        while time.perf_counter() - t0 < timeout_s:
            t = time.perf_counter()
            d = self._detect()
            if d.get('found'):
                seen = True
                z = zt.update(d['zone_lo'], d['zone_hi'], d['needle_pos'])
                if z is not None: self.zone = z; ag.set_zone(*z)
                ts = ag.update(t, d['needle_pos']) if self.zone is not None else None
                if ts is not None:
                    while time.perf_counter() < ts: pass          # busy-wait for sub-ms accuracy
                    t_press = self._press()
                    return dict(pressed=True, ts=t_press, p_reg=self._settle(t_press))
            else:
                ag.update(t, None)
            dt = self.period - (time.perf_counter() - t)
            if dt > 0: time.sleep(dt)
        return dict(pressed=False, ts=None, p_reg=None) if seen else None

    def _settle(self, t_press):
        last = None; t_end = t_press + self.settle_s
        while time.perf_counter() < t_end:
            d = self._detect()
            if d.get('found'):
                p = d['needle_pos']
                if last is not None and abs(p - last) < 0.004:
                    self.agent.feedback(t_press, p); return p
                last = p
            time.sleep(self.period)
        return None
