"""G1 quick check: python3 tools/dev/g1test.py"""
import sys, os; sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
from bench import real_eval
from bot import vision
r = real_eval.evaluate_real(vision.detect, verbose=True)
