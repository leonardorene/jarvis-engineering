# Weekly budget policy — owner decision, 2026-12-01

The global ceiling for Jarvis missions on providers with a **percentage-native weekly window** is 95% used. The standard weekly reserve is 5%. This decision is recorded as confirmed in the Jarvis Orchestrator Knowledge Log by the canonical Writer (id `499ce219882e186335b3`). It does not resume a mission suspended for a security incident.

| Weekly usage | Policy | Admission in this candidate |
| --- | --- | --- |
| Below 80% | Normal operation | Existing provider, mission and safety gates apply. |
| 80% to below 90% | Economy; prioritize deliveries | Existing gates apply; the coordinator still needs to prioritize work. |
| 90% to below 95% | Only complete increments whose work, latency margin and closing fit | The pure `weekly_budget_decision` gate supports a complete budget. Automatic routing defers until J02b supplies and verifies that plan. |
| 95% and above | Suspend new execution | Only safety and checkpoint preservation are permitted. |

`contracts/provider-policy.json` is the single threshold source. `providers.py` applies 5% to the weekly native percentage window and retains the 20% short-window reserve and the legacy quota gate. `efficiency.py` reads the same policy for short and weekly in-flight checks, planning and projection. `intel/planner.py` carries both limits into a proposed mission. Copilot remains blocked while its native unit is unverified; credit/request units are not converted into percentages.

## Impact map and release gates

| Surface | Current change or next gate |
| --- | --- |
| Contracts/policies | Weekly 5% and short-window 20% fields; mission schema currently exposes the weekly `reserve_percent` and rules text carries both. J02b must add a typed complete-increment plan with provenance before bounded admission. |
| Adapters/telemetry | Keep native units, sample age, account identity, reset and additional-spend checks. A fresh weekly percentage plus validated plan is required for 90–95%; no conversion for Copilot. |
| Gates | Provider selection and route admission fail closed at 90% without a complete plan and at 95% for any new work. Existing individual budgets, concurrency, circuit breakers, security suspensions and short-window gates stay binding. |
| Tests | Boundary tests cover 80, 90, 95, complete versus incomplete increments, short-window independence, Copilot refusal and in-flight margins. Run the full offline suite and contract/smoke checks before proposing activation. |
| Skills and documentation | Any Jarvis coordinator, release or provider-routing skill that repeats the 80% weekly ceiling must read this policy and remove its duplicate threshold. Historical v1.0 release evidence remains dated evidence. Update active operator runbooks and installation only after the J02b validation and independent review. |

This branch changes offline policy and gates only. It does not install a package, change Traycer settings, dispatch agents, clear security suspensions, or activate a scheduler. The J02b complete-increment runtime consumer and independent validation remain required before an operator can admit new work in the 90–95% band.
