#!/usr/bin/env python3
"""F20SC Coursework 2: data analytics of lichess chess games.

Run with command line arguments for the CLI (see ``cw2.py --help``), or with
no arguments to start the GUI.
"""

import sys


def run_gui() -> int:
    """Start the tkinter GUI, or explain why it cannot start."""
    try:
        from chess_analytics.gui import main as gui_main
    except ModuleNotFoundError as exc:
        if exc.name in ("tkinter", "_tkinter"):
            print("cw2.py: the GUI needs tkinter, which this Python installation lacks "
                  "(python.org installers include it; with Homebrew: brew install python-tk). "
                  "Run cw2.py --help for CLI usage.", file=sys.stderr)
            return 1
        raise
    return gui_main()


def main() -> int:
    """Dispatch to the GUI (no arguments) or the command line interface."""
    if len(sys.argv) == 1:
        return run_gui()
    from chess_analytics.cli import main as cli_main
    return cli_main(sys.argv[1:])


if __name__ == "__main__":
    sys.exit(main())
