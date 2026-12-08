"""Entry point: `claude-rekordbox` runs the MCP server over stdio."""

import logging
import sys


def main() -> None:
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
