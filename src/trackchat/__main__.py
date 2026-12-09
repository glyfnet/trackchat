"""Entry point: `trackchat` (or `python -m trackchat`) runs the MCP server over stdio.

`trackchat doctor` instead checks the setup and prints a report;
`trackchat desktop install|uninstall` connects the Claude desktop app (FR-85);
`trackchat writes on|off` turns library changes on or off (D-28).
"""

import logging
import sys


def main() -> None:
    args = sys.argv[1:]
    if args == ["doctor"]:
        from trackchat.doctor import main as doctor

        logging.basicConfig(stream=sys.stderr, level=logging.WARNING)
        sys.exit(doctor())
    if args[:1] == ["writes"] and args[1:] in (["on"], ["off"]):
        from trackchat.config import default_data_dir, set_writes_enabled

        on = args[1] == "on"
        try:
            state = set_writes_enabled(default_data_dir(), on)
        except (OSError, ValueError) as exc:
            sys.stderr.write(f"trackchat writes: {exc}\n")
            sys.exit(1)
        sys.stdout.write(f"Writes are {'on' if on else 'off'} ({state.path}).\n")
        sys.exit(0)
    if args[:1] == ["desktop"]:
        from trackchat.desktop import main as desktop

        sys.exit(desktop(args[1:]))
    if args:
        sys.stderr.write(
            "usage: trackchat [doctor | desktop {install,uninstall} | writes {on,off}]\n"
        )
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
