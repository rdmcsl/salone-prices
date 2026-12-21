"""One-shot collector command for a separate scheduled job; never run in web workers."""
import argparse
from datetime import date, timedelta
from pathlib import Path
from . import collect


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--submitter", help="enrolled reporter assigned to the covered scopes")
    parser.add_argument("--discover", action="store_true")
    parser.add_argument("--since", type=date.fromisoformat, default=date.today()-timedelta(days=365))
    args = parser.parse_args(argv)
    today = date.today()
    results = []
    for feed in ("wfp", "npra"):
        command = ["--feed", feed, "--since", args.since.isoformat(), "--as-of", today.isoformat(),
                   "--output", str(args.output_dir / today.isoformat() / (feed + ".csv"))]
        if args.submitter:
            command += ["--submitter", args.submitter]
        # Research only once per scheduled run; source fetches remain independent.
        if args.discover and feed == "wfp":
            command.append("--discover")
        results.append(collect.main(command))
    return max(results)


if __name__ == "__main__":
    raise SystemExit(main())
