# Development checkpoint: baseline + recovery assessment

Source plan: docs/JARVIS-2.0-MASTER-PLAN.md.
Imported immutable documentation and non-executable reference files from 31d440c. The baseline manifest describes the historical transfer, not the current branch head.
WP00: source inventory started; weekly-policy branch is the code baseline. EC01 and J03a diverge on e2e/planner/tests; J03a also overlaps providers and policy. No automatic merge of rejected/WIP branches.
WP04 preliminary isolated policy: recovery_policy.assess and jarvis assess-recovery classify a declared failure, with explicit non-authority. Security suspends; unknown effects reconcile; benign retry requires distinct causal repair and no-effect references, quiescence or no start, closed circuit and no prior retry. References are not verified by this advisory component; future EC01 must consume current, authenticated/verified facts under its lock. No actual retry, reservation, or isolation enforcement is added.
Tests: test_recovery_policy.py covers positive/negative controls and CLI. CI and independent review pending at commit time. No native validation or release activation.
