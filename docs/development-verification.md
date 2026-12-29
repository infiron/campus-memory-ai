# Development verification

| Level | When to use it | Scope |
| --- | --- | --- |
| Routine | Localized change with bounded callers, or developer tooling | Affected tests and the direct evidence required for the affected acceptance rows. For tooling, use a read-only lookup or isolated fixture where practical. |
| Integration | Shared services, role and authorization boundaries, persistence, or cross-module flows | Routine evidence plus affected producer/consumer and role/state checks, including negative cases and relevant browser or data-integrity evidence. |
| Release | Final candidate or a change with release-wide impact | Comprehensive regression and the applicable gates in the Phase 6A final acceptance plan, with candidate revision, environment, fixtures, commands, results and blocker disposition recorded. |

Levels select regression scope. The matrix and acceptance plan govern row credit at every level. Retain the security, authorization, data integrity, and browser checks specified for each affected row. Repeat affected gates when a candidate change can invalidate their evidence. Reuse prior evidence only where its revision, environment, and scope are still applicable. Use separately authorized workflows for external gates.

## Find requirements and existing tests

From the repository root, with the backend Python environment active, use the current batch matrix. The helper reads it in place.

```powershell
python scripts/phase6a_matrix.py "$matrix" FR-05-05 BR-03 BR-04 BR-05
python scripts/phase6a_matrix.py "$matrix" --check
```

Set `$matrix` to the path of `phase-6a-batch-matrix.csv` in the [evidence folder](phase-6a-current.md). With no IDs, the helper prints counts. `--check` additionally checks table structure, status/credit consistency, and whether closed rows have a recorded evidence entry. Open the cited artifacts to assess coverage, revision and validity.

Start test selection from the row's mapped evidence and touched callers. Inspect relevant test names with `rg -n '^def test_' <test-files>`. For the current batch, start with `backend/tests/test_claim_review.py` and `backend/tests/test_phase6a_qa_scope.py`; select exact pytest node IDs or both modules as coverage warrants. A name match is a lead. Inspect its assertions and expand to affected boundaries.

## Run quietly and retain the run

Use a disposable checkout with the backend environment active. The test fixture uses a fixed SQLite path inside that checkout, so run only one pytest process per checkout. Use unique temporary paths, omit opt-in live providers, and keep full logs local. From the root in PowerShell:

```powershell
$run = Join-Path ([IO.Path]::GetTempPath()) ("campus-pytest-" + [guid]::NewGuid())
$log = "$run.log"
python -B -m pytest -q --basetemp "$run" backend/tests/test_phase6a_qa_scope.py *> $log
$result = $LASTEXITCODE
"pytest exit $result | full log: $log"
Select-String -LiteralPath $log -Pattern '^FAILED ', '^ERROR ', '^= .* in [0-9.]+s =$', '^[0-9]+ (passed|failed|skipped|errors?|warnings?|deselected)'
if ($result -ne 0) { exit $result }
```

Replace the example test path as needed. A nonzero exit includes setup, collection, and empty-selection errors. Inspect the full log when the summary is insufficient. Keep the full acceptance artifacts in the established evidence folder when a row requires them. The existing README documents the offline FI-3 runner and browser setup. Use those entry points on approved disposable fixtures.
