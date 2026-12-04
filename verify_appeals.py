"""Single verification entry point: full unittest regression plus appeal HTTP demos.

Exits non-zero if any unittest or any appeal rehearsal fails, so the platform
verify command propagates failures through a single argv entry.
"""
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
DEMO_CASES = ('baseline', 'early', 'ordered', 'rejected')


def main():
    suite = subprocess.run([sys.executable, '-B', 'check_project.py'], cwd=ROOT)
    if suite.returncode != 0:
        return suite.returncode
    for case in DEMO_CASES:
        print(f'--- appeal demo: {case} ---', flush=True)
        result = subprocess.run([sys.executable, '-B', 'appeal_demo.py', case], cwd=ROOT)
        if result.returncode != 0:
            print(f'appeal demo {case} failed with exit {result.returncode}', file=sys.stderr)
            return result.returncode
    print(f'ALL CHECKS PASSED: unittest regression + {len(DEMO_CASES)} appeal demos')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
