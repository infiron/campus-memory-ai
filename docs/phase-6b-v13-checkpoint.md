# V1.3 Phase 6B stabilization checkpoint

Batch 4 is complete. The local tag `v1.3-local-cutover` freezes the exact application and test candidate `2da89bd68184b6a856c6dfde28238b7e4cfa729f` on `phase-6b-v13`. This checkpoint records evidence without changing the candidate.

- Unified offline backend regression on the exact candidate used disposable SQLite fixtures, disabled live providers, and left opt-in Ollama tests skipped. Result: 479 passed, 3 skipped, 1 warning in 639.62s (0:10:39), exit 0. Evidence log: `phase6b-v13-final-2da89bd.log`.
- Accepted evidence carries forward from the 65-test focused run and 82-test follow-up, the Chrome 159 session, contribution and D-09 rehearsal, two network-disabled Docker starts, and the rollback rehearsal on `4d22f34`. The application, scripts, Docker configuration, dependency pins and runbook match the rehearsed revision `8e922b1`.
- Local canonical cutover is ready for owner execution after separate authorization, confirmation of the actual SQLite path, stopped writers, and a verified backup. Use the [local cutover runbook](v13-local-role-cutover.md). Use compatibility commit `4d22f34` with the reversed database if rollback is needed.
- The frozen V1.2 evidence, recovered history, `rey` and all 13 formal acceptance gaps retain their prior status. Legacy read and reversal compatibility remain available. This checkpoint awards no additional formal V1.2 acceptance credit.
