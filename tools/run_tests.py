"""The whole suite, fast: everything in parallel (pytest-xdist), then the speed-budget tests alone.

    python tools/run_tests.py            # 8 workers
    python tools/run_tests.py -n 4       # fewer workers; extra arguments go to both pytest runs

Plain `pytest -q` still runs everything in one process.
"""
from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def main(argv: list[str]) -> int:
    workers = ["-n", "8"]
    if "-n" in argv:
        i = argv.index("-n")
        workers, argv = argv[i:i + 2], argv[:i] + argv[i + 2:]
    py = [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", *argv]
    print(f"1/2 parallel ({workers[1]} workers), the speed budgets left out", flush=True)
    rc = subprocess.call([*py, *workers, "--dist", "loadfile", "-m", "not timing"], cwd=ROOT)
    print("2/2 the speed budgets, alone", flush=True)
    rc2 = subprocess.call([*py, "-m", "timing"], cwd=ROOT, env={**os.environ})
    rc2 = 0 if rc2 == 5 else rc2  # 5: no test selected (a filter left none)
    return rc or rc2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
