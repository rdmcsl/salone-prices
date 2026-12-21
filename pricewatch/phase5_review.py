"""Explicit independent batch approval of an individually cross-checked candidate file."""
import argparse
import csv
from datetime import date
import os
from psycopg.conninfo import conninfo_to_dict
from . import pilot, store
from .model import validate


def approve(conn, rows, reviewer, reason, evidence, sharing, asof):
    if not evidence or not sharing or not reason.strip():
        raise ValueError("evidence, public-sharing attestation and reason required")
    if not pilot.enabled():
        raise ValueError("pilot mode required")
    checked = [validate(row, asof) for row in rows]
    if not checked or len(checked) != len({r["fingerprint"] for r in checked}):
        raise ValueError("nonempty unique checked file required")
    approved = 0
    with conn.transaction():
        who = pilot.account(conn, reviewer, ("reviewer", "admin"))
        # The reviewer identifies the exact observations by content fingerprint.
        # Never approve a complete pending queue merely because it exists.
        for row in checked:
            item = conn.execute("""SELECT id,status,submitted_by FROM pricewatch.observations
                     WHERE fingerprint=%s FOR UPDATE""", (row["fingerprint"],)).fetchone()
            if not item or item["submitted_by"].casefold() == who.casefold():
                raise ValueError("missing observation or self-review")
            if item["status"] == "approved":
                continue
            if item["status"] != "pending":
                raise ValueError("candidate no longer pending")
            store.review(conn, item["id"], "approved", who, reason)
            approved += 1
    return approved


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("candidate_csv")
    parser.add_argument("--reviewer", required=True)
    parser.add_argument("--reason", required=True)
    parser.add_argument("--evidence-checked", action="store_true")
    parser.add_argument("--public-sharing-checked", action="store_true")
    args = parser.parse_args()
    try:
        if (os.getenv("PRICEWATCH_STAGING") != "true" or
                conninfo_to_dict(os.getenv("PRICEWATCH_DATABASE_URL", "")).get("dbname")
                != "pricewatch_staging"):
            raise ValueError("isolated staging required")
        with store.connect() as conn, open(args.candidate_csv, encoding="utf-8-sig", newline="") as f:
            if conn.execute("SELECT current_database() AS db").fetchone()["db"] != "pricewatch_staging":
                raise ValueError("wrong database")
            n = approve(conn, csv.DictReader(f), args.reviewer, args.reason,
                        args.evidence_checked, args.public_sharing_checked, date.today())
        print(f"Independently approved {n} candidates.")
    except Exception:
        print("Batch review failed; no partial approval. Check evidence, assignments, source status and reviewer role.")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
