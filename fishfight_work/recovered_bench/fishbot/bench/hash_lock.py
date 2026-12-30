"""SHA-256 lock of the whole benchmark directory (code + data).  The lock file lives OUTSIDE bench/.
lock()   : write BENCH_LOCK.sha256 (once, before the bot improvement loop starts)
verify() : recompute and compare; raises RuntimeError on ANY difference (file added/removed/changed)."""
import hashlib, os, sys
HERE = os.path.dirname(os.path.abspath(__file__))
LOCK = os.path.join(os.path.dirname(HERE), 'BENCH_LOCK.sha256')
SKIP = ('__pycache__',)

def _file_hashes():
    out = []
    for root, dirs, files in os.walk(HERE):
        dirs[:] = sorted(d for d in dirs if d not in SKIP)
        for f in sorted(files):
            if f.endswith('.pyc'): continue
            p = os.path.join(root, f); rel = os.path.relpath(p, HERE).replace(os.sep, '/')
            h = hashlib.sha256()
            with open(p, 'rb') as fh:
                for chunk in iter(lambda: fh.read(1 << 20), b''): h.update(chunk)
            out.append((rel, h.hexdigest()))
    return out

def digest():
    items = _file_hashes()
    h = hashlib.sha256()
    for rel, hx in items: h.update(rel.encode() + b'\0' + hx.encode() + b'\n')
    return h.hexdigest(), items

def lock():
    d, items = digest()
    with open(LOCK, 'w') as f:
        f.write('ROOT_SHA256 %s\nFILES %d\n' % (d, len(items)))
        for rel, hx in items: f.write('%s  %s\n' % (hx, rel))
    return d

def verify(raise_on_fail=True):
    if not os.path.exists(LOCK):
        raise RuntimeError('BENCH_LOCK.sha256 missing - benchmark was never locked')
    want = open(LOCK).readline().split()[1]
    d, items = digest()
    ok = (d == want)
    if not ok and raise_on_fail:
        # report which files differ
        old = {l.split('  ', 1)[1].strip(): l.split('  ', 1)[0] for l in open(LOCK).read().splitlines()[2:]}
        new = dict(items)
        diff = sorted(set(k for k in set(old) | set(new) if old.get(k) != new.get(k)))
        raise RuntimeError('BENCHMARK HASH MISMATCH! expected %s got %s; differing files: %s' % (want[:16], d[:16], diff[:20]))
    return ok, d

if __name__ == '__main__':
    if len(sys.argv) > 1 and sys.argv[1] == 'lock':
        print('locked', lock())
    else:
        ok, d = verify(raise_on_fail=False); print('verify', 'OK' if ok else 'MISMATCH', d)
