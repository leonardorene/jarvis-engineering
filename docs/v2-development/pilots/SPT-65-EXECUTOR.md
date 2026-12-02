# SPT-65 — executor task packet (proposal for owner freeze)

Repository: sinali-core--service. Source revision: 477ea0fec5b1f065c34f04452aa5622b9325e0dc. Implement test coverage only. The operator must supply an isolated source export of this exact revision; no historical solution, PR discussions, prior agent memory, credentials or shared worktree.

## Requirements
1. Authenticated admin: list and detail of class reviews delegate to the service and return its result.
2. Resolve: booking ID, decision and admin ID are forwarded to the service.
3. Non-admin: list access is rejected and service is not called.
4. Run focused route tests and record counts; an independently operated SC-REVIEW-003 E2E validation is mandatory for full pilot acceptance.

Write only test/modules/live-class/class-review-routes.test.js (new file). Do not edit production code, existing tests, dependency manifests, lockfiles, migrations, configuration or CI. Use existing test facilities and mocks; no new dependencies. Read modules/live-class/routes/class-review.js from supplied base. Focused command: node --test test/modules/live-class/class-review-routes.test.js. No database, network, cloud services, deployment, credentials or E2E run by executor. Provide diff, test exit and pass/fail/skip counts, exact source revision and uncertainties. Do not access history or external solution. Stop on scope or environment ambiguity. No instruction here authorizes launch.

This packet is based on operator-frozen requirements plus read-only inspection of the base route. It is not the historical solution and does not prescribe test code or number of tests.
