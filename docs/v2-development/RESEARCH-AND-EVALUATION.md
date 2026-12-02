# Research-informed Jarvis design — 2026-12-01

Evidence reviewed at abstract/public-summary level, not a systematic review. Local effect sizes remain unknown; no external benchmark result is a promise for Sinali.

| Source | Finding | Jarvis decision |
|---|---|---|
| [Google Research, scaling agent systems (2026)](https://research.google/blog/towards-a-science-of-scaling-agent-systems-when-and-why-agent-systems-work/) | 180 configurations; task structure matters, sequential tasks can lose substantially | Serial default, explicit dependency DAG, parallel only after local matched evidence and disjoint capacity/scope |
| [Agentless, FSE 2025](https://conf.researchr.org/details/fse-2025/fse-2025-research-papers/85/Demystifying-LLM-based-Software-Engineering-Agents) | Structured localization, repair, validation can be competitive | Deterministic first; minimize generative coordination |
| [SWE-Skills-Bench, preprint 2026](https://arxiv.org/abs/2603.15401) | 39/49 skills gave no pass-rate gain, average +1.2%; compatibility matters | Future selective skills registry pinned to versions, measured ablations, no blanket injection |
| [Lost in the Middle, TACL 2024](https://aclanthology.org/2024.tacl-1.9/) | Context placement affects retrieval | Compact handoff index, retrieve evidence on demand, authoritative constraints first |
| [MAST, 2025](https://arxiv.org/abs/2503.13657) | Specification, inter-agent alignment, verification/termination failures | Explicit handoff contracts and independent review |
| [ESEM 2026 peer-aware coordination](https://doi.org/10.4230/LIPIcs.ESEM.2026.18) | Peer action-space observation improved results in evaluated two-agent setup | Share SHAs, state and evidence; retain isolated worktrees rather than adopt shared writes |
| [METR RCT 2025](https://doi.org/10.48550/arxiv.2507.09089), [design update 2026](https://metr.org/blog/2026-02-24-uplift-update/) | Early-2025 tools slowed experienced maintainers by 19% in this trial; follow-up selection limitations | Measure actual task time, not self-reported perceived speed |
| [Field experiments, Management Science 2026](https://doi.org/10.1287/mnsc.2025.00535) | 26.08% more tasks across 4,867 developers using completion assistants | Distinct setting/outcome; no pooling with METR or projection to Jarvis |
| [MSR 2026 autonomous agents vs IDEs](https://doi.org/10.1145/3793302.3793589) | Observational study links adoption to maintainability risks | Track static warnings, complexity, duplication and defects alongside throughput |
| [SWE-bench Pro](https://arxiv.org/abs/2509.16941) | Long-horizon tasks and stronger benchmark design | Frozen comparable task set, hidden acceptance tests and holdout incidents |

## Implementation now
- delegation_policy.advise: advisory only, serial default, deterministic steps, mandatory review recommendations on high risk, at most two proposed parallel tasks across distinct providers; nonoverlapping scope/resources; local evidence required. Five pairs is a conservative proposed minimum for exploration, not statistical proof. Capacity and evidence inputs are declarations until controller verified; no dispatch permission.
- evidence_handoff.prepare: exact mission/plan/claim/revision binding, distinct roles, bounded 8192-byte structured index, actual artifact digest validation, no full transcript. Does not prove reviewer identity or criterion coverage against plan; must be integrated into verified authority before native use.

## Local effectiveness protocol (not executed)
Pre-register 10+ matched task pairs across bug fixes, cross-service changes, tests, and operational recovery; randomize order/condition where feasible and avoid solving the identical task twice with retained context. Pin repo/acceptance tests/provider/model/reasoning and time/budget ceilings. Compare v1.0.1 vs v2 and single vs selective parallel independently; isolate skill ablation. Report accepted/attempted, elapsed and active human time including failures, quota deltas by shared account only, native token coverage, actual spend vs API equivalent, defects/rework, static analysis deltas and interventions. Report uncertainty and excluded/missing measurements, no percentage uplift without observed baseline. No new paid calls without approval. Keep safety gates regardless of experimental outcomes.
