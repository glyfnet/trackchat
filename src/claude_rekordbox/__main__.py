"""Entry point: `claude-rekordbox` runs the MCP server over stdio.

`claude-rekordbox doctor` instead checks the setup and prints a report.
"""

import logging
import sys


def main() -> None:
    args = sys.argv[1:]
    if args == ["doctor"]:
        from claude_rekordbox.doctor import main as doctor

        logging.basicConfig(stream=sys.stderr, level=logging.WARNING)
        sys.exit(doctor())
    if args:
        sys.stderr.write("usage: claude-rekordbox [doctor]\n")
        sys.exit(2)

    # Stdout is the MCP transport (D-12): log to stderr only.
    logging.basicConfig(
        stream=sys.stderr,
        level=logging.INFO,
        format="%(asctime)s %(name)s %(levelname)s %(message)s",
    )
    from claude_rekordbox.server import build_server

    build_server().run("stdio")


if __name__ == "__main__":
    main()
