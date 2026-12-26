# Phase 6A current checkpoint

Phase 6A is open. The latest recorded local checkpoint is `rey` at `97c1eea`. Check the actual checkout before relying on that revision. Current scope is independent local verification with disposable synthetic fixtures.

**Next batch.** FR-05-05 and BR-03 through BR-05 cover claim grouping, course/version and term scope, cross-school separation, official facts versus supplementary evidence, and time applicability. Start with the applicable matrix rows and the scoped tests in [the verification guide](development-verification.md). Record gaps before proposing corrections.

**Accepted baseline.** The batch matrix records 194/248 verified overall, 194/237 excluding external gates, and 202/236 mandatory local rows closed. The remaining 34 mandatory local rows are open. D6A-08 and D6A-09 were locally accepted at `69a2f28` and `97c1eea`. Preserve the accepted targeted evidence. The 432-pass unified backend run at `41a7bcb` is preliminary for final acceptance.

**Blockers and prerequisites.** D6A-10 and D6A-11 corrections await approval. Final acceptance still requires a recorded candidate, the remaining mandatory local gates, continuous offline FI-3 browser coverage, confirmed historical SQLite fixtures, and complete keyboard and physical-mobile evidence. Formal load, independent AI/citation evaluation, and external/cloud gates have separate prerequisites in the final plan.

## Open only what the task needs

| Need | Source |
| --- | --- |
| Row criteria, status, and mapped evidence | `Targeted acceptance/phase-6a-batch-matrix.csv` in the Phase 6A evidence folder. Use the lookup in the [verification guide](development-verification.md). |
| Last accepted batch, results, and next work | Last relevant checkpoint in `phase-6a-batch-progress.md` beside the matrix |
| Open rows, defects, and audit evidence | `phase-6a-batch-gaps.md`, `phase-6a-d6a-10.md`, `phase-6a-d6a-11.md`, and, for audit work, `phase-6a-audit-action-matrix.csv` beside the matrix |
| Final gates, prerequisites, and repeat criteria | `phase-6a-final-acceptance-plan.md` beside the matrix |
| Product setup or test history | Relevant sections of [README](../README.md), [test report](../TEST_REPORT.md), [traceability](../REQUIREMENTS_TRACEABILITY.md), or [development handover](../DEVELOPMENT_HANDOVER.md) |

The evidence folder is maintained outside Git. On the original workstation it is under `Documents/ChatGPT/学生会/Campus Memory AI Phase 6A`. On another checkout, use the authorized evidence location. If it is unavailable, report that limitation before claiming current evidence or closing a row.

## Handoff

Refresh this checkpoint when the active batch, accepted baseline, blocker, or next action changes. Record the candidate revision, affected row IDs, evidence paths and disposition in the existing batch progress record when acceptance work changes. Keep the checkpoint to the current state and link the detailed record.
