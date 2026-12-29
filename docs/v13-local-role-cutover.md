# V1.3 local SQLite role cutover

Use this checklist after the owner authorizes the actual local database change and the frozen V1.3 candidate passes its gates. For rehearsal, use a disposable synthetic copy for every database path. Run the commands from the original repository using PowerShell and its existing backend virtual environment.

## 1. Stop and verify

Record the full candidate commit, the compatibility rollback commit `4d22f34`, the current launcher and its settings. Verify a clean `phase-6b-v13` checkout at the approved commit. Identify the absolute SQLite path from the effective configuration of the running process. The native default is `backend/campus_memory.db`. The default Compose host path is `data/campus_memory.db`. An environment value takes precedence over the native dotenv file. Confirm the file with the operator before proceeding.

Stop the native Uvicorn process and its reload child with Ctrl+C in the launcher terminal. If Compose owns the process, run `docker compose stop campus-memory`. Stop every other worker, scheduled script, or local process that may write the selected database, and confirm none remains. Keep the application closed to users until the smoke gate passes.

## 2. Make and verify the backup

Use an access-restricted backup folder outside the repository. Keep the pre-cutover backup immutable after recording its checksum. The SQLite backup API includes committed WAL contents. Preserve the database files and sidecars during the procedure.

```powershell
$ErrorActionPreference = 'Stop'
$PSNativeCommandUseErrorActionPreference = $true
$python = (Resolve-Path -LiteralPath './backend/.venv/Scripts/python.exe').Path
$db = (Resolve-Path -LiteralPath (Read-Host 'Confirmed absolute database path')).Path
$backupDir = (Resolve-Path -LiteralPath (Read-Host 'Existing restricted backup directory')).Path
$backup = Join-Path $backupDir ("campus-pre-v13-" + (Get-Date -Format 'yyyyMMdd-HHmmss') + ".sqlite")
if (Test-Path -LiteralPath $backup) { throw 'Backup path already exists' }

$backupCode = @'
from contextlib import closing
from pathlib import Path
import sqlite3
import sys

src, dst = map(Path, sys.argv[1:])
with dst.open("xb"):
    pass
with closing(sqlite3.connect(src.as_uri() + "?mode=ro", uri=True)) as source:
    with closing(sqlite3.connect(dst)) as backup:
        source.backup(backup)
'@
$checkCode = @'
from contextlib import closing
from pathlib import Path
import sqlite3
import sys
from collections import Counter
import json

with closing(sqlite3.connect(Path(sys.argv[1]).as_uri() + "?mode=ro", uri=True)) as db:
    if db.execute("PRAGMA integrity_check").fetchall() != [("ok",)] or db.execute("PRAGMA foreign_key_check").fetchone():
        raise SystemExit("SQLite integrity or foreign-key check failed")
    counts = Counter()
    for (stored,) in db.execute("SELECT roles FROM users"):
        roles = json.loads(stored)
        if not isinstance(roles, list) or not roles or any(type(role) is not str for role in roles):
            raise SystemExit("Invalid stored user roles")
        counts.update(roles)
    if len(sys.argv) > 2 and (counts.keys() - {"ordinary_user", "reviewer", "admin", "super_admin"}):
        raise SystemExit("Noncanonical stored roles remain")
    print("SQLite integrity, foreign keys and role inventory:", dict(sorted(counts.items())))
'@
$backupCode | & $python -B - $db $backup
$checkCode | & $python -B - $backup
$backupHash = (Get-FileHash -LiteralPath $backup -Algorithm SHA256).Hash
$backupHash | Set-Content -LiteralPath "$backup.sha256"
```

Keep the source path, backup path, checksum, candidate and rollback commits, and output in the restricted local cutover record. Before touching the selected target, rehearse these migration and reverse commands on a separate verified backup copy and check ownership and effective staff permissions.

## 3. Normalize while writers are stopped

From the repository root:

```powershell
Push-Location backend
try { & $python -B -m app.role_migration normalize --sqlite-file $db }
finally { Pop-Location }
$checkCode | & $python -B - $db canonical
if ((Get-FileHash -LiteralPath $backup -Algorithm SHA256).Hash -ne $backupHash) {
    throw 'Backup checksum changed'
}
```

The command uses the explicit file, runs under a SQLite writer lock, blocks exceptional arrays, and commits role changes with the versioned migration event. Any failed command, invalid inventory, or unexpected zero-change result with legacy values is a stop condition. Escalate exceptional account IDs and interrupted or preexisting migration records before restart. Keep the backup and selected database intact for diagnosis.

## 4. Restart and smoke test

Restart the approved candidate with the original settings and the migrated SQLite path. For the native launcher, run the existing virtual environment from `backend` using `python -B -m uvicorn app.main:app --host 127.0.0.1 --port 8000` with the confirmed SQLite URL. For Compose, use only the approved V1.3 image with the verified mount and the recorded environment. Smoke tests on rehearsal copies must use offline or disabled providers.

- Confirm HTTP 200 from `/` and `/api/health`, then refresh a previously valid session and verify its user ID and effective roles. Check guest contribution denial.
- Verify a former Viewer sees the experience and course entry points and can read previously owned records. On the disposable smoke fixture, create a new Ordinary User and save both types of draft. Confirm an ordinary account cannot read another account’s drafts or use the staff endpoints.
- Check reviewer and administrator screens, explicit staff contribution grants, and the super-administrator boundary. Check a historical role event and the migration summary. The raw reversal record remains database-restricted.
- Confirm drafts and pending content remain private. Record results before reopening the local service.

## 5. Roll back if a gate fails

Stop the V1.3 writers again. First take and verify a **new** backup of the current database using step 2 with a different filename. Keep the original pre-cutover backup. Prefer in-place role-only reversal with the V1.3 migration tool. This preserves accounts and content written after the first backup.

```powershell
Push-Location backend
try { & $python -B -m app.role_migration reverse --sqlite-file $db }
finally { Pop-Location }
$checkCode | & $python -B - $db
```

Start compatibility commit `4d22f34` with the reversed database and the same settings. Retest identity, existing and new ownership, staff grants, and audit history. An ordinary account created after cutover reverses to `reader` and retains contribution access under this compatibility build. If role-only reversal fails, keep both backups and the current file. Only if no post-backup writes need to survive, and with explicit operator approval, restart against a verified copy of the pre-cutover backup at a new path. Verify the original backup checksum before copying. A stock V1.2 build cannot supply the approved reader contribution recovery.
