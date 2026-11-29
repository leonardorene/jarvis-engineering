# Memory-core concurrency test: CI incident diagnostics (separate from functional work)

Incident: run 46300274188 attempt 1, commit `ae66974`: `test_concurrent_stop_events_preserve_distinct_entries` raised `TimeoutError: timed out waiting for Jarvis memory lock`; attempt 2 on the same commit passed. `memory-core` was not changed on that branch. The test was not modified, disabled or weakened.

| Environment | Runs | Result |
| --- | --- | --- |
| macOS, 8 CPUs, Python 3.14 | 10 | 10 passed (`macos-py314-10runs.txt`) |
| Local Docker `python:3.12-slim`, Linux kernel 7.0 (linuxkit), `--cpus=2` | 10 | 10 passed (`linux-py312-container-10runs.txt`) |

Method: `scripts/repeat_test.py` (hard cap of 10 runs), one test, run in a throwaway container using the public image (no registry account, no paid service, no GitHub Actions minutes). Container `nproc` reported 8 because `--cpus` is a quota, not a CPU mask.

## Conclusion: inconclusive
20 passes do not show the test is stable, and the CI failure was **not** reproduced. The container is not the GitHub runner (different kernel, filesystem, noisy neighbours). Cause remains undetermined; hypotheses (lock contention or runner load) are unproven. Not run: a manual GitHub Actions workflow loop (would consume Actions minutes, and incremental cost could not be confirmed). If the failure recurs in CI, capture the failing attempt's log first; only then consider changing the lock timeout, as a separate reviewed change.
