# PROGRESS — FishFight v4 (Khối A): HOÀN TẤT (HARDENED)

## Done
- Reproduced v3 baseline: run_all PASS 12/12, hash_lock OK 350d30c5…59e3,
  ab_bench g4 seeds 1–4 = 4783/4800 = 99.65 %, miss_table khớp 04_log.
- Zig 0.13.0 obtained from PyPI wheel `ziglang==0.13.0` (`/home/user/.cache/zig/zig`);
  cross-build works; same source produces Linux harness `fftest4` (gcc, 0 warnings) and
  `FishFight_Bot_v4.exe` (Zig, 0 warnings, 84 992 B, sha256 acb925ed…9b39dd).
- Dev baseline seeds 1–6 = 7172/7200 = 99.61 % (`logs/dev_baseline.log`).
- S4(a): 10 distinct timing hypotheses A/B-tested on dev seeds (`logs/ab_v4.log`):
  H1 SNAP 99.49, H2 SWITCH 99.26, H3 KALFAST 99.50, H4 BOUNDS 99.61, H5 VROUND 99.61,
  H6 CHGEARLY 99.62, H7 FRAMEFIT 99.53, H8 CAF10 99.56, H9 ZONE3 99.61, H10 TAUMED 99.54.
  None >= +0.05 -> all reverted; timing core identical to v3.
- S4(b): Windows-readiness review; minimal Win32-justified fixes (SendInput return check,
  shcore per-monitor DPI fallback, balanced timeBeginPeriod/EndPeriod, LCG reservoir) and
  `calib` CLI mode (capture cadence, DwmFlush pacing, SendInput->GetAsyncKeyState loopback).
- S4(c): 4 image queries / 17 candidates -> 0 new usable images (duplicates of locked bench
  or different game/Fisch); reported honestly in BAO_CAO_v4.md.
- S2: `tests/run_all.py` extended to 13/13 PASS on final v4 source (`logs/run_all_v4.log`);
  bench lock still OK 350d30c5…59e3.
- S3: held-out seeds 7–10 run once on final v3 and v4: g4 4784/4800 = 99.67 % both,
  sub 1595/1600 = 99.69 % both, CPU 57 µs (`logs/heldout_*`).
- S5: outcome HARDENED (no timing gain, no real-image gain).
- S6/S7: BAO_CAO_v4.md, PROGRESS.md, SHA256SUMS_v4.txt, logs/, v4 section appended to
  00_DOC_NAY_TRUOC.md; states "chưa chạy trên Windows thật", no 100 % claim.

## Result
HARDENED — no regression, v4 exe + calib + Win32 hardening delivered with logs.

## Next
User: run `FishFight_Bot_v4.exe calib` (Notepad foreground), then `dry`, then live >= 3 matches,
and send `FishFight_log.txt` + `FishFight_tau.txt` + `FishFight_calib.txt` for real-machine diagnosis.

## Assumptions
- End user runs a single Windows x64 exe, no install, bot self-presses via SendInput scan 0x39.
- PyPI's Zig 0.13.0 wheel is the exact compiler version specified in 00_DOC_NAY_TRUOC.md §5.
- `calib` key-loopback must not run while Roblox is foreground (it sends SPACE); guard implemented.

## Open gaps
- Nothing executed on real Windows/Roblox yet (Linux cross-compile + locked sim + 8 real images only).
