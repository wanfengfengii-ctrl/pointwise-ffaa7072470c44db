"""Single demo entry point covering ordinary rounds and every appeal rehearsal."""
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
DEMO_CASES = ('baseline', 'early', 'ordered', 'rejected')


def main():
    print('=== ordinary round demo (Q17) ===', flush=True)
    ordinary = subprocess.run([sys.executable, '-B', 'demo.py'], cwd=ROOT)
    if ordinary.returncode != 0:
        return ordinary.returncode
    for case in DEMO_CASES:
        print(f'=== appeal demo: {case} ===', flush=True)
        result = subprocess.run([sys.executable, '-B', 'appeal_demo.py', case], cwd=ROOT)
        if result.returncode != 0:
            print(f'appeal demo {case} failed with exit {result.returncode}', file=sys.stderr)
            return result.returncode
    print('ALL DEMOS PASSED')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
