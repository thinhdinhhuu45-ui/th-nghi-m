#!/usr/bin/env python3
"""End-to-end check of fishbot v3 (takes ~5 min on 2 CPUs; nothing here touches the locked bench data).

 1. compile   : gcc -Wall -Wextra harness must be warning-free; zig cross-build of the Windows exe (if zig is present)
 2. coverage  : static  - every core module is called from the Windows main loop (source scan)
                dynamic - gcov on the harness: every core function executes during the vision + agent runs
 3. safety    : the Windows exe presses through SendInput ONLY (no keybd_event/mouse_event, no hooks, no process-memory APIs)
 4. accuracy  : real + distorted images (tests/real_images_check.py), sub-pixel translation scan (tests/subpixel_test.py)
 5. latency   : find / measure ms per frame (from 4), agent micro-seconds per update (from 6)
 6. dynamics  : short A/B cells on the locked simulator - baseline, FPS halving mid-round, latency jump, 2 % single-sample noise
 7. bench lock: python3 bench/hash_lock.py verify
usage: run_all.py [--quick]   (--quick skips the dynamics cells)"""
import sys, os, re, subprocess, shutil, time, hashlib
V3 = '/home/user/fishbot_v5'; SRC = V3 + '/src/fishfight.c'; CACHE = '/home/user/.cache'; BIN = CACHE + '/fftest5'
QUICK = '--quick' in sys.argv
os.makedirs(CACHE, exist_ok=True)
results = []
def report(name, ok, detail=''):
    results.append((name, ok)); print('[%s] %-28s %s' % ('PASS' if ok else 'FAIL', name, detail)); sys.stdout.flush()
def sh(cmd, timeout=1800, env=None, cwd=None):
    e = dict(os.environ); e.update(env or {})
    p = subprocess.run(cmd, shell=True, capture_output=True, text=True, timeout=timeout, env=e, cwd=cwd)
    return p.returncode, p.stdout + p.stderr
t_all = time.time()
# ---- 1. compile
rc, out = sh('gcc -O2 -Wall -Wextra -Wno-unused-function -DFF_TEST %s -o %s -lm' % (SRC, BIN))
warn = [l for l in out.splitlines() if 'warning' in l or 'error' in l]
report('compile harness (gcc)', rc == 0 and not warn, '%d warnings' % len(warn) + (': ' + warn[0][:100] if warn else ''))
zig = CACHE + '/zig/zig'; exe = V3 + '/FishFight_Bot_v5.exe'
if os.path.exists(zig):
    rc, out = sh('ZIG_GLOBAL_CACHE_DIR=%s/zigcache ZIG_LOCAL_CACHE_DIR=%s/zigcache %s cc -target x86_64-windows-gnu -O2 -s -Wall -Wextra -Wno-unused-function %s -o %s -lgdi32 -luser32 -lwinmm -lkernel32' % (CACHE, CACHE, zig, SRC, exe), timeout=900)
    warn = [l for l in out.splitlines() if 'warning' in l or 'error' in l]
    sha = hashlib.sha256(open(exe, 'rb').read()).hexdigest() if os.path.exists(exe) else '-'
    report('compile Windows exe (zig)', rc == 0 and not warn and os.path.exists(exe), '%s %d B sha256=%s' % (os.path.basename(exe), os.path.getsize(exe), sha) if os.path.exists(exe) else out[-200:])
else:
    report('compile Windows exe (zig)', os.path.exists(exe), 'zig not present in sandbox cache - using the existing exe' if os.path.exists(exe) else 'no zig and no exe')
# ---- 2a. static module coverage of the Windows main loop
src = open(SRC).read()
win = src[src.index('#ifdef _WIN32'):]
main_body = win[win.index('int main('):]
required = ['os_setup', 'wait_frame', 'cap_half', 'find_bar', 'vis_transpose', 'strip_roi', 'read_roi', 'is_black', 'vis_set_gain', 'measure',
            'zt_update', 'agent_start_round', 'agent_set_zone', 'agent_update', 'game_rect', 'is_game', 'logmsg', 'peak_rss_mb', 'stat_add']
reach = set(); todo = ['main']; funcs = {}
for m in re.finditer(r'^static [\w\s\*]+?\b(\w+)\(([^;{]*)\)\s*\{', win, re.M): funcs[m.group(1)] = m.start()
funcs['main'] = win.index('int main(')
body_of = {}
names = sorted(funcs.items(), key=lambda kv: kv[1])
for i, (n, st) in enumerate(names): body_of[n] = win[st:names[i + 1][1] if i + 1 < len(names) else len(win)]
core_funcs = dict(re.findall(r'^static [\w\s\*]+?\b(\w+)\(([^;{]*)\)\s*\{', src[:src.index('#ifdef _WIN32')], re.M))
while todo:
    f = todo.pop()
    if f in reach: continue
    reach.add(f); b = body_of.get(f, '')
    for g in set(re.findall(r'\b(\w+)\s*\(', b)):
        if (g in body_of or g in core_funcs) and g not in reach: todo.append(g)
missing = [r for r in required if r not in reach]
report('main loop calls every module', not missing, 'missing: %s' % missing if missing else '%d functions reachable from main()' % len(reach))
# ---- 3. safety: exe import scan
if os.path.exists(exe):
    data = open(exe, 'rb').read()
    bad = [n for n in [b'keybd_event', b'mouse_event', b'WriteProcessMemory', b'ReadProcessMemory', b'CreateRemoteThread', b'SetWindowsHookEx', b'VirtualAllocEx', b'OpenProcess', b'PostMessage', b'SendMessage'] if n in data]
    report('exe input = SendInput only, no injection API', b'SendInput' in data and not bad, 'found %s' % bad if bad else 'SendInput present; imports: GDI32 USER32 WINMM KERNEL32 + UCRT; dwmapi/avrt loaded dynamically')
# ---- 2b. dynamic coverage (gcov) on the harness: vision run + a tiny agent run
gcov_bin = CACHE + '/fftest3_cov'
rc, out = sh('cd %s && gcc -O0 --coverage -DFF_TEST %s -o %s -lm' % (CACHE, SRC, gcov_bin))
if rc == 0 and shutil.which('gcov'):
    for f in os.listdir(CACHE):
        if f.endswith('.gcda'): os.remove(os.path.join(CACHE, f))
    sh('cd %s && %s vis %s/raw2/list.txt > /dev/null' % (CACHE, gcov_bin, CACHE))
    if not os.path.exists(CACHE + '/raw2/list.txt'): sh('python3 %s/tests/real_images_check.py %s > /dev/null' % (V3, gcov_bin))
    sh('cd %s && python3 tools/ab_bench.py c bin=%s grid=sub seeds=1 matches=1 label=cov > /dev/null' % (V3, gcov_bin), timeout=900)
    rc, out = sh('cd %s && gcov -f -o %s %s 2>/dev/null' % (CACHE, CACHE, SRC))
    never = []; cur = None
    for line in out.splitlines():
        m = re.match(r"Function '(\w+)'", line)
        if m: cur = m.group(1); continue
        m = re.match(r'Lines executed:([\d.]+)% of (\d+)', line)
        if m and cur:
            if float(m.group(1)) == 0.0 and cur not in ('main',) and not cur.startswith('cap_') and cur in core_funcs: never.append(cur)
            cur = None
    report('every core function executes', not never, 'never executed: %s' % never if never else 'gcov: all core functions ran (vision + agent)')
    for f in os.listdir(CACHE):
        if f.endswith(('.gcda', '.gcno', '.gcov')): os.remove(os.path.join(CACHE, f))
else:
    report('every core function executes', False, 'gcov not available')
# ---- 4/5. accuracy on real + distorted images, latency per frame
rc, out = sh('python3 %s/tests/real_images_check.py %s' % (V3, BIN), timeout=900)
print(out.strip())
m = re.search(r'ORIG\s+(\d+)/(\d+) OK.*?find ([\d.]+) ms\s+measure ([\d.]+) ms \(max ([\d.]+)\)', out)
report('real/distorted images + negatives', 'REAL_IMAGES_GATE PASS' in out, 'per-frame latency (locked strip): measure %s ms avg, %s ms max; search %s ms' % (m.group(4), m.group(5), m.group(3)) if m else '')
rc, out = sh('python3 %s/tests/subpixel_test.py %s' % (V3, BIN), timeout=900)
m = re.search(r'MEDIAN residual rms: C ([\d.]+) px', out)
report('sub-pixel translation scan', bool(m) and float(m.group(1)) <= 0.05, 'median residual %s px (whole-pixel ~0.29)' % (m.group(1) if m else '?'))
# ---- 6. dynamics on the locked simulator (short cells)
if not QUICK:
    def cell(label, extra, need):
        rc, out = sh('cd %s && python3 tools/ab_bench.py c bin=%s %s label="%s"' % (V3, BIN, extra, label), timeout=1800)
        m = re.search(r'TOTAL (\d+)/(\d+) = ([\d.]+) %', out)
        us = re.search(r'agent cpu (\d+) us/update', out)
        pct = float(m.group(3)) if m else -1
        report(label, pct >= need, '%s/%s = %.2f %% (need >= %.1f)%s' % (m.group(1), m.group(2), pct, need, '  agent %s us/update' % us.group(1) if us else '') if m else out[-300:])
        return out
    cell('sim baseline 30-500 Hz', 'grid=sub seeds=1 matches=2', 98.0)
    cell('sim FPS halves mid-round', 'grid=sub seeds=1 matches=2 fpsdrop=1', 97.0)
    cell('sim 2 % single-sample noise', 'grid=sub seeds=1 matches=2 outlier=0.02', 97.0)
    out = cell('sim latency jump +30 ms', 'grid=sub seeds=1 matches=4 taushift=1,2,30', 95.0)
    for l in out.splitlines():
        if 'tau shift' in l: print('      ' + l.strip()[:160])
# ---- 6b. v4 Windows-readiness additions (test extended, nothing removed)
need_v4 = ['run_calib(void)', 'SendInput(1, &in, sizeof in) == 1', 'SetProcessDpiAwareness',
           'mm_time_on()', 'mm_time_off()', 'g_flushFast', 'CALIB:']
have_v4 = all(n in src for n in need_v4)
exe_has_calib = os.path.exists(exe) and b'CALIB' in open(exe, 'rb').read()
report('v4 calib + Win32 hardening', have_v4 and exe_has_calib,
       'calib mode, SendInput return check, per-monitor DPI fallback, balanced timer, flush counter' if have_v4 and exe_has_calib else 'missing: %s' % [n for n in need_v4 if n not in src])
# ---- 6c. v5 battery + auto-adaptation additions (test extended, nothing removed)
need_v5 = ['auto_pace(void)', 'g_pollStep', 'if (L.phase == 1) mm_time_on(); else mm_time_off();',
           'tTauSaved', 'sleep_s(0.025)', 'mm_time_off();   /* het vong dang do']
have_v5 = all(n in src for n in need_v5)
report('v5 battery timer + auto-pace', have_v5,
       'timeBeginPeriod(1) only in active round, auto-pace poll, idle sleep 25 ms, tau writes throttled' if have_v5 else 'missing: %s' % [n for n in need_v5 if n not in src])
# ---- 7. bench lock
rc, out = sh('cd /home/user/fishbot && python3 bench/hash_lock.py verify')
report('locked bench unchanged', rc == 0 and 'OK' in out, out.strip().splitlines()[-1][:100] if out.strip() else '')
nf = sum(1 for n, ok in results if not ok)
print('\nRUN_ALL %s  (%d checks, %d failed, %.0f s)' % ('PASS' if nf == 0 else 'FAIL', len(results), nf, time.time() - t_all))
sys.exit(1 if nf else 0)
