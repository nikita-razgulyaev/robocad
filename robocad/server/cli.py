"""`robocad cli --stdio`: one JSON-RPC request per line in, one response per line out."""

from __future__ import annotations

import argparse
import json
import sys

from robocad.server.dispatcher import handle
from robocad.session.session import Session


def run_stdio(session: Session | None = None) -> None:
    session = session or Session()
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            request = json.loads(line)
        except json.JSONDecodeError:
            response = {
                "jsonrpc": "2.0",
                "id": None,
                "error": {"code": -32700, "message": "Parse error"},
            }
        else:
            response = handle(session, request)
        sys.stdout.write(json.dumps(response, ensure_ascii=False) + "\n")
        sys.stdout.flush()


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog="robocad", description="RoboCAD headless core")
    sub = parser.add_subparsers(dest="mode", required=False)
    cli = sub.add_parser("cli", help="JSON-RPC over stdio")
    cli.add_argument("--stdio", action="store_true", required=True)
    gui = sub.add_parser("gui", help="start the core and open the UI window")
    gui.add_argument("--no-window", action="store_true", help="print the URL instead of opening it")
    sub.add_parser("serve", help="WebSocket JSON-RPC on 127.0.0.1 (needs ROBOCAD_TOKEN)")
    args = parser.parse_args(argv)
    if args.mode is None:
        args.mode, args.no_window = "gui", False
    if args.mode == "cli":
        run_stdio()
    elif args.mode == "gui":
        from robocad.shell import run_gui

        run_gui(no_window=args.no_window)
    elif args.mode == "serve":
        from robocad.server.app import serve

        serve()


if __name__ == "__main__":
    main()
