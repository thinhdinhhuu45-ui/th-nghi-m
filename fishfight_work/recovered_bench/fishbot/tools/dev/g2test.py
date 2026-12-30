"""Official G2 (random distortions): python3 tools/dev/g2test.py PER_IMAGE"""
import sys, os; sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
from bench import real_eval
from bot import vision
per = int(sys.argv[1]) if len(sys.argv) > 1 else 10
r = real_eval.evaluate_robust(vision.detect, per_image=per, verbose=True, log_path='runs/g2_dev.jsonl')
print({k: v for k, v in r.items() if not isinstance(v, (list, dict))})
