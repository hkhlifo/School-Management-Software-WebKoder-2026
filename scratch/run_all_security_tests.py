import subprocess
import sys
import os

TESTS = [
    # Critical (2)
    "scratch/test_issue1_fix.py",
    "scratch/test_issue2_fix.py",
    # High (10)
    "scratch/test_issue3_fix.py",
    "scratch/test_issue4_fix.py",
    "scratch/test_issue5_fix.py",
    "scratch/test_issue6_fix.py",
    "scratch/test_issue7_fix.py",
    "scratch/test_issue8_9_fix.py",
    "scratch/test_issue10_fix.py",
    "scratch/test_issue11_fix.py",
    "scratch/test_issue12_fix.py",
    # Medium (28)
    "scratch/test_medium1_fix.py",
    "scratch/test_medium2_fix.py",
    "scratch/test_medium3_fix.py",
    "scratch/test_medium4_fix.py",
    "scratch/test_medium5_fix.py",
    "scratch/test_medium6_fix.py",
    "scratch/test_medium7_fix.py",
    "scratch/test_medium8_fix.py",
    "scratch/test_medium9_fix.py",
    "scratch/test_medium10_fix.py",
    "scratch/test_medium11_fix.py",
    "scratch/test_medium12_fix.py",
    "scratch/test_medium13_fix.py",
    "scratch/test_medium14_fix.py",
    "scratch/test_medium15_fix.py",
    "scratch/test_medium16_fix.py",
    "scratch/test_medium17_fix.py",
    "scratch/test_medium18_fix.py",
    "scratch/test_medium19_fix.py",
    "scratch/test_medium20_fix.py",
    "scratch/test_medium21_fix.py",
    "scratch/test_medium22_fix.py",
    "scratch/test_medium23_fix.py",
    "scratch/test_medium24_fix.py",
    "scratch/test_medium25_fix.py",
    "scratch/test_medium26_fix.py",
    "scratch/test_medium27_fix.py",
    "scratch/test_medium28_fix.py",
    # Low (10)
    "scratch/test_low1_fix.py",
    "scratch/test_low2_fix.py",
    "scratch/test_low3_fix.py",
    "scratch/test_low4_fix.py",
    "scratch/test_low5_fix.py",
    "scratch/test_low6_fix.py",
    "scratch/test_low7_fix.py",
    "scratch/test_low8_fix.py",
    "scratch/test_low9_fix.py",
    "scratch/test_low10_fix.py",
    # Pre-Deployment Hardening (4)
    "scratch/test_sec01_sec05_fix.py",
    "scratch/test_sec03_fix.py",
    "scratch/test_sec04_headers_fix.py",
    "scratch/test_db_and_academic_queries.py",
]

def main():
    print("=" * 70)
    print("RUNNING COMPLETE SECURITY REMEDIATION TEST SUITE (54 SUITES TOTAL)")
    print("=" * 70)

    passed = 0
    failed = []

    for t in TESTS:
        if not os.path.exists(t):
            print(f"[MISSING] {t}")
            failed.append((t, "File not found"))
            continue

        res = subprocess.run([sys.executable, t], capture_output=True, text=True)
        if res.returncode == 0:
            print(f"[PASS] {t}", flush=True)
            passed += 1
        else:
            print(f"[FAIL] {t}", flush=True)
            print(res.stdout, flush=True)
            print(res.stderr, flush=True)
            failed.append((t, res.stderr or res.stdout))

    print("=" * 70, flush=True)
    print(f"RESULTS: {passed}/{len(TESTS)} PASSED | {len(failed)} FAILED", flush=True)
    print("=" * 70, flush=True)

    if failed:
        sys.exit(1)

if __name__ == "__main__":
    main()
