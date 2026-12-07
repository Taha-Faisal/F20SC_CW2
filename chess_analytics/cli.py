"""Command line interface used by ``cw2.py``.

Supported invocations (this module):

    cw2.py --raw-data=IN --outfile=OUT
    cw2.py --datafile=FILE --popular-openings [--time-control=TC] [--min-rating=X] [--max-rating=Y]
    cw2.py --datafile=FILE --top10 --time-control=TC
    cw2.py --datafile=FILE --players-similar-to=NAME --time-formats
    cw2.py --datafile=FILE --players-similar-to=NAME --black-openings

Adding a new analysis
---------------------
1. Add its arguments in :func:`build_parser` (put the "which analysis" flag
   in the ``analysis`` mutually exclusive group).
2. Write a ``run_<analysis>(args, games) -> int`` function.
3. Register it in :data:`ANALYSES` keyed by the argparse ``dest`` of the
   flag.  :func:`main` loads the data file once and dispatches to it.

Exit codes: 0 success, 1 runtime/data error, 2 bad command line usage.
"""

from __future__ import annotations

import argparse
import sys
from typing import Callable, Optional, Sequence

import pandas as pd

from .dataset import TIME_CONTROLS, load_games
from .errors import ChessAppError
from .improvement import format_improvement_table, most_improved
from .openings import GameFilter, draw_popularity, opening_popularity
from .preprocessing import preprocess

# Section 2.4: Player similarity imports.
from .similarity import (
    most_similar,
    time_format_distances,
    black_opening_distances
)

EXIT_OK, EXIT_ERROR, EXIT_USAGE = 0, 1, 2


class UsageError(Exception):
    """The command line is malformed (unknown argument, bad combination...)."""


class _Parser(argparse.ArgumentParser):
    """ArgumentParser that raises :class:`UsageError` instead of exiting.

    This lets :func:`main` report every error in one consistent way.
    """

    def error(self, message: str) -> None:  # type: ignore[override]
        raise UsageError(message)


def _time_control(value: str) -> str:
    """argparse type: case-insensitive time control with a clear error message."""
    normalised = value.strip().lower()
    if normalised not in TIME_CONTROLS:
        raise argparse.ArgumentTypeError(
            f"invalid time control {value!r} (choose from {', '.join(TIME_CONTROLS)})"
        )
    return normalised


def _rating(value: str) -> int:
    """argparse type: an integer rating bound (the spec only allows integer bounds)."""
    try:
        return int(value.strip())
    except ValueError:
        raise argparse.ArgumentTypeError(
            f"invalid rating {value!r} (expected a whole number, e.g. 1500)"
        ) from None


def build_parser() -> argparse.ArgumentParser:
    """Create the parser for every supported command line option."""
    parser = _Parser(
        prog="cw2.py",
        description="Analyse lichess chess game metadata. Run without arguments for the GUI.",
        allow_abbrev=False,  # "--top" must not silently mean "--top10"
    )

    prep = parser.add_argument_group("preprocessing")
    prep.add_argument("--raw-data", metavar="IN",
                      help="raw lichess PGN file (.pgn or .pgn.zst) to preprocess")
    prep.add_argument("--outfile", metavar="OUT",
                      help="where to save the preprocessed CSV (.csv or .csv.gz)")

    analysis = parser.add_argument_group("analysis")
    analysis.add_argument("--datafile", metavar="FILE", help="preprocessed data file")
    analysis.add_argument("--time-control", metavar="TC", type=_time_control,
                          help=f"one of: {', '.join(TIME_CONTROLS)}")

    # Section 2.2: optional game rating bounds (inclusive).
    analysis.add_argument("--min-rating", metavar="X", type=_rating,
                          help="lowest game rating to include (with --popular-openings)")
    analysis.add_argument("--max-rating", metavar="Y", type=_rating,
                          help="highest game rating to include (with --popular-openings)")

    which = analysis.add_mutually_exclusive_group()

    # Section 2.2: opening popularity bar chart.
    which.add_argument("--popular-openings", action="store_true",
                       help="bar chart of openings used in at least 1%% of games "
                            "(optional --time-control, --min-rating, --max-rating)")

    which.add_argument("--top10", action="store_true",
                       help="show the 10 most improved players (needs --time-control)")

    # Section 2.4: Select the player to compare.
    which.add_argument(
        "--players-similar-to",
        metavar="NAME",
        help="show the 10 most similar players"
    )

    # Section 2.4: Select only one similarity metric.
    metrics = analysis.add_mutually_exclusive_group()

    metrics.add_argument(
        "--time-formats",
        action="store_true",
        help="compare players by time format preferences"
    )

    metrics.add_argument(
        "--black-openings",
        action="store_true",
        help="compare players by favourite black openings"
    )

    return parser


def _validate(args: argparse.Namespace) -> None:
    """Check option combinations that argparse cannot express."""

    # Section 2.4: Validate player similarity arguments.
    if args.players_similar_to is not None:

        # A player name must be provided.
        if not args.players_similar_to.strip():
            raise UsageError(
                "--players-similar-to requires a player name"
            )

        # One similarity metric must be selected.
        if not (args.time_formats or args.black_openings):
            raise UsageError(
                "choose --time-formats or --black-openings"
            )

        # Similarity analysis uses all supported time formats.
        if args.time_control is not None:
            raise UsageError(
                "player similarity cannot use --time-control"
            )

    # Similarity metrics cannot be used without a selected player.
    elif args.time_formats or args.black_openings:
        raise UsageError(
            "similarity metrics require --players-similar-to"
        )

    # Section 2.2: rating bounds only make sense for opening popularity.
    if (args.min_rating is not None or args.max_rating is not None) and not args.popular_openings:
        raise UsageError("--min-rating and --max-rating can only be used with --popular-openings")

    preprocessing = args.raw_data is not None or args.outfile is not None
    analysis_flags = [dest for dest in ANALYSES if getattr(args, dest, False)]

    if preprocessing:
        if args.raw_data is None or args.outfile is None:
            raise UsageError("--raw-data and --outfile must be used together")
        if args.datafile is not None or analysis_flags:
            raise UsageError("preprocessing (--raw-data) cannot be combined with an analysis")
        return

    if args.datafile is None:
        raise UsageError("specify --raw-data/--outfile to preprocess, or --datafile with an analysis")
    if not analysis_flags:
        raise UsageError("--datafile needs an analysis option, e.g. --top10")
    if args.top10 and args.time_control is None:
        raise UsageError("--top10 requires --time-control (bullet, blitz or rapid)")


def run_preprocessing(args: argparse.Namespace) -> int:
    """Handle ``--raw-data=IN --outfile=OUT``."""
    def report_progress(read: int, kept: int) -> None:
        print(f"\r  {read:,} games read, {kept:,} kept", end="", file=sys.stderr, flush=True)

    print(f"Preprocessing {args.raw_data} ...", file=sys.stderr)
    stats = preprocess(args.raw_data, args.outfile, progress_callback=report_progress)
    print(file=sys.stderr)
    print(stats.summary())
    print(f"Preprocessed data saved to {args.outfile}")
    return EXIT_OK


def run_popular_openings(args: argparse.Namespace, games: pd.DataFrame) -> int:
    """Handle ``--popular-openings [--time-control=TC] [--min-rating=X] [--max-rating=Y]``.

    Prints the percentages and then shows the bar chart in a matplotlib window.
    """
    game_filter = GameFilter(args.time_control, args.min_rating, args.max_rating)
    shares, total = opening_popularity(games, game_filter)

    if total == 0:
        print(f"No games match the selection ({game_filter.describe()}).")
        return EXIT_OK
    if shares.empty:
        print(f"No opening was played in at least 1% of the {total:,} games "
              f"({game_filter.describe()}).")
        return EXIT_OK

    print(f"{total:,} games analysed ({game_filter.describe()}); "
          f"{len(shares)} openings played in at least 1% of them:")
    for opening, pct in shares.items():
        print(f"  {opening:<35} {pct:6.2f}%")

    import matplotlib.pyplot as plt  # imported here so other commands start fast

    fig, ax = plt.subplots(figsize=(max(8, 0.45 * len(shares) + 2), 6),
                           layout="constrained")
    draw_popularity(ax, shares, game_filter, total)
    plt.show()
    plt.close(fig)
    return EXIT_OK


def run_top10(args: argparse.Namespace, games: pd.DataFrame) -> int:
    """Handle ``--top10 --time-control=TC``."""
    table = most_improved(games, args.time_control)
    print(f"Top {len(table)} most improved {args.time_control} players\n")
    print(format_improvement_table(table))
    return EXIT_OK


# Section 2.4: Player similarity analysis.
def run_similarity(
    args: argparse.Namespace,
    games: pd.DataFrame
) -> int:
    """Run the selected player similarity analysis.

    Args:
        args: Command-line arguments supplied by the user.
        games: DataFrame containing preprocessed chess games.

    Returns:
        Exit code indicating successful execution.
    """
    # Select the requested similarity metric.
    if args.time_formats:
        metric = time_format_distances
    else:
        metric = black_opening_distances

    # Calculate and rank the most similar players.
    table = most_similar(
        games, args.players_similar_to, metric
    )

    # Display the results.
    print(
        f"Top {len(table)} players similar to "
        f"{args.players_similar_to}\n"
    )

    # Handle cases where no matching players are available.
    if table.empty:
        print("No matching players found.")
    else:
        print(
            table.to_string(
                float_format=lambda value: f"{value:.2f}"
            )
        )

    return EXIT_OK


#: Analysis flag (argparse dest) -> handler.  Teammates register new analyses here.
ANALYSES: dict[str, Callable[[argparse.Namespace, pd.DataFrame], int]] = {
    "popular_openings": run_popular_openings,  # Section 2.2
    "top10": run_top10,
    "players_similar_to": run_similarity,  # Section 2.4
}


def main(argv: Optional[Sequence[str]] = None) -> int:
    """Parse ``argv``, run the requested task and return an exit code.

    Errors are reported on stderr as one clear line; no traceback is shown
    for expected problems (bad arguments, bad files, bad values).
    """
    parser = build_parser()
    try:
        args = parser.parse_args(argv)
        _validate(args)
    except UsageError as exc:
        print(parser.format_usage(), end="", file=sys.stderr)
        print(f"cw2.py: error: {exc}", file=sys.stderr)
        return EXIT_USAGE

    try:
        if args.raw_data is not None:
            return run_preprocessing(args)
        games = load_games(args.datafile)
        handler = next(ANALYSES[dest] for dest in ANALYSES if getattr(args, dest, False))
        return handler(args, games)
    except ChessAppError as exc:
        print(f"cw2.py: error: {exc}", file=sys.stderr)
        return EXIT_ERROR
    except KeyboardInterrupt:
        print("\ncw2.py: interrupted", file=sys.stderr)
        return EXIT_ERROR
    except MemoryError:
        print("cw2.py: error: not enough memory to process this data file", file=sys.stderr)
        return EXIT_ERROR
