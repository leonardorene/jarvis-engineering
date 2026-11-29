#!/usr/bin/env python3
"""Run one memory-core test N times (max 10) and print per-run outcome. Observational only: passes do not prove stability."""
import subprocess, sys, time
n = min(int(sys.argv[2]) if len(sys.argv) > 2 else 10, 10)
name = sys.argv[1] if len(sys.argv) > 1 else 'JarvisMemoryTests.test_concurrent_stop_events_preserve_distinct_entries'
for i in range(1, n + 1):
    t = time.monotonic()
    r = subprocess.run([sys.executable, '-m', 'unittest', f'test_jarvis_memory.{name}'], cwd='memory-core', capture_output=True, text=True)
    print(f'run {i}: exit={r.returncode} seconds={time.monotonic() - t:.2f}' + ('' if r.returncode == 0 else ' ' + r.stderr.strip().splitlines()[-1]))
