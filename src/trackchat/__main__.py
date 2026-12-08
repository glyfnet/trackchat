"""Entry point: `trackchat` runs the MCP server over stdio.

`trackchat doctor` instead checks the setup and prints a report.
"""

import logging
import sys


def main() -> None:
    args = sys.argv[1:]
    if args == ["doctor"]:
        from trackchat.doctor import main as doctor

        logging.basicConfig(stream=sys.stderr, level=logging.WARNING)
        sys.exit(doctor())
    if args:
        sys.stderr.write("usage: trackchat [doctor]\n")
        sys.exit(2)

    # Stdout is the MCP transport (D-12): log to stderr only.
    logging.basicConfig(
        stream=sys.stderr,
        level=logging.INFO,
        format="%(asctime)s %(name)s %(levelname)s %(message)s",
    )
    from trackchat.server import build_server

    build_server().run("stdio")


if __name__ == "__main__":
    main()
