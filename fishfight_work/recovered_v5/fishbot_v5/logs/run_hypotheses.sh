#!/bin/bash
cd /home/user/fishbot_v4
BIN=/home/user/.cache/fftest4_exp
run_h() {
  name="$1"; shift
  echo "=== HYPOTHESIS $name  env: $* ==="
  env "$@" python3 tools/ab_bench.py c bin=$BIN grid=g4 seeds=1,2,3,4,5,6 label=$name
  echo ""
}
run_h H0_baseline
run_h H1_SNAP HSNAP=1
run_h H2_SWITCH HSWITCH=1
run_h H3_KALFAST HKALFAST=1
run_h H4_BOUNDS HBOUNDS=1
run_h H5_VROUND HVROUND=1
run_h H6_CHGEARLY HCHGEARLY=1
run_h H7_FRAMEFIT HFRAMEFIT=1
run_h H8_CAF10 HCAFTHR=10
run_h H9_ZONE3 HZONE3=1
run_h H10_TAUMED HTAUMED=1
