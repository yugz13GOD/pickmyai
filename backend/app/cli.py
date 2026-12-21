"""Command line: `python -m app.cli seed|research|recommend|chat`."""
from __future__ import annotations

import argparse
import json

from .db import init_db, session_scope


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(prog="pickmyai")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("seed")
    r = sub.add_parser("research")
    r.add_argument("--provider", action="append")
    r.add_argument("--due", action="store_true")
    r.add_argument("--discover", action="store_true")
    c = sub.add_parser("chat")
    c.add_argument("message")
    args = ap.parse_args(argv)
    from .main import bootstrap
    init_db()
    bootstrap()
    with session_scope() as s:
        if args.cmd == "research":
            from .agents.orchestrator import run_research
            run = run_research(s, provider_ids=args.provider, only_due=args.due, discover=args.discover, trigger="cli")
            print(json.dumps({"run": run.id, "status": run.status, "stats": run.stats, "error": run.error}, indent=2))
        elif args.cmd == "chat":
            from .agents.advisor import chat
            out = chat(s, args.message)
            print(out["answer"])
        else:
            print("seeded")


if __name__ == "__main__":
    main()
