#!/usr/bin/env python3
"""Run every test: unit (offline, about 10 s), browser (headless Chrome on local stand-in pages, about 30 s) and,
with --live, the live checks against LeetCode, GitHub and the scraping practice sites (about a minute).

    python3 tests/run_all.py            unit + browser
    python3 tests/run_all.py --live     unit + browser + live
    python3 tests/run_all.py --only unit
Logs go to tests/out/.
"""
from __future__ import annotations

import argparse
import shutil
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
STAGES = {
    "unit": [sys.executable, str(HERE / "test_unit.py")],
    "browser": ["node", str(HERE / "browser_test.mjs")],
    "live": [sys.executable, str(HERE / "test_live.py")],
}


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--live", action="store_true", help="also run the live checks (network)")
    ap.add_argument("--only", choices=sorted(STAGES), help="run one stage")
    a = ap.parse_args()
    stages = [a.only] if a.only else ["unit", "browser"] + (["live"] if a.live else [])
    out = HERE / "out"
    out.mkdir(exist_ok=True)
    print(f"Running: {', '.join(stages)}   (logs in tests/out/)")
    failed, t0 = [], time.time()
    for name in stages:
        cmd = STAGES[name]
        if not shutil.which(cmd[0]) and not Path(cmd[0]).exists():
            print(f"skip  {name:10s} ({cmd[0]} is not installed)")
            continue
        s = time.time()
        r = subprocess.run(cmd, capture_output=True, text=True, cwd=HERE.parent)
        log = out / f"{name}.log"
        log.write_text(r.stdout + r.stderr)
        tail = [ln for ln in (r.stdout + r.stderr).strip().splitlines() if ln.strip()][-1:] or [""]
        ok = r.returncode == 0
        print(f"{'ok  ' if ok else 'FAIL'}  {name:10s} {time.time() - s:5.0f} s   {tail[0][:90]}")
        if not ok:
            failed.append(name)
    print(f"\n{'ALL PASSED' if not failed else 'FAILED: ' + ', '.join(failed)} in {(time.time() - t0) / 60:.1f} min")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
