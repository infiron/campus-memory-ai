"""Read the Phase 6A batch matrix without changing any acceptance records."""

import argparse
import csv
import sys
from pathlib import Path


CREDIT = "Mandatory local row credit"
EVIDENCE = (
    "Automated evidence", "Browser / manual evidence", "SQLite / integration evidence",
)
DETAILS = (
    "Status", CREDIT, "V1.2 expected behavior and acceptance", "Current locations",
    *EVIDENCE, "Remaining gap", "Minimum sufficient verification", "Later dependency",
)
STATUS_BY_CREDIT = {
    "Closed": {"VERIFIED", "PARTIALLY VERIFIED"},
    "Open": {"PARTIALLY VERIFIED", "CONFIRMED DEFECT", "NOT VERIFIED"},
    "Advisory excluded": {"PARTIALLY VERIFIED", "NOT VERIFIED"},
    "Tracked separately as external-gate row": {"EXTERNAL GATE"},
}


def read_matrix(path):
    rows = {}
    with path.open(encoding="utf-8-sig", newline="") as stream:
        reader = csv.DictReader(stream, strict=True)
        columns = reader.fieldnames or []
        missing = {"ID", *DETAILS}.difference(columns)
        if missing:
            raise ValueError(f"missing columns: {', '.join(sorted(missing))}")
        if len(set(columns)) != len(columns):
            raise ValueError("duplicate column names")
        for row in reader:
            if None in row or None in row.values():
                raise ValueError(f"line {reader.line_num}: wrong number of columns")
            identifier = row["ID"].strip()
            if not identifier or identifier in rows:
                raise ValueError(f"line {reader.line_num}: empty or duplicate ID {identifier!r}")
            rows[identifier] = row
    if not rows:
        raise ValueError("matrix has no rows")
    return rows


def consistency_errors(rows, check_evidence):
    for identifier, row in rows.items():
        credit, status = row[CREDIT], row["Status"]
        if status not in STATUS_BY_CREDIT.get(credit, ()):
            yield f"{identifier}: unexpected status/credit pair {status!r} / {credit!r}"
        if check_evidence and credit == "Closed" and not any(
            row[field].strip()
            and not row[field].strip().lower().startswith(("no ", "none", "n/a"))
            for field in EVIDENCE
        ):
            yield f"{identifier}: closed row has no recorded evidence entry"


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("matrix", type=Path)
    parser.add_argument("ids", nargs="*", metavar="ID")
    parser.add_argument("--check", action="store_true", help="Check row consistency")
    args = parser.parse_args()
    try:
        rows = read_matrix(args.matrix)
    except (OSError, ValueError, csv.Error) as error:
        parser.exit(1, f"{args.matrix}: {error}\n")

    identifiers = [identifier.upper() for identifier in args.ids]
    unknown = [identifier for identifier in identifiers if identifier not in rows]
    if unknown:
        parser.error(f"unknown requirement IDs: {', '.join(unknown)}")

    # Check classifications before using them as denominators.
    errors = list(consistency_errors(rows, args.check))
    if errors:
        parser.exit(1, "\n".join(errors) + "\n")

    if identifiers:
        for identifier in identifiers:
            print(identifier)
            for field in DETAILS:
                if rows[identifier][field].strip():
                    print(f"  {field}: {rows[identifier][field]}")
    else:
        verified = sum(row["Status"] == "VERIFIED" for row in rows.values())
        external = sum(row["Status"] == "EXTERNAL GATE" for row in rows.values())
        closed = sum(row[CREDIT] == "Closed" for row in rows.values())
        opened = sum(row[CREDIT] == "Open" for row in rows.values())
        print(f"Verified: {verified}/{len(rows)} overall; "
              f"{verified}/{len(rows) - external} excluding external gates")
        print(f"Mandatory local: {closed}/{closed + opened} closed; {opened} open")
    if args.check:
        print("Matrix consistency checks passed.")


if __name__ == "__main__":
    main()
