"""Private read-only preflight. Never prints a DSN or credentials."""
from .staging import readiness

def main():
    bad=readiness()
    if bad:
        print("Staging release gate failed: "+", ".join(bad))
        return 1
    print("Staging release gate passed")
    return 0

if __name__=="__main__":raise SystemExit(main())
