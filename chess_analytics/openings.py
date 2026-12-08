"""Opening popularity analysis (requirement 2.2).

Which openings are played in at least 1% of the games in a user-selected
time control and game rating range?

The analysis is a pure function (DataFrame in, result out); drawing is a
separate function that draws onto any matplotlib ``Axes``, so the CLI can
show it in a pyplot window and the GUI can embed the same chart in a Tk
canvas.

Public interface
----------------
opening_popularity(games, game_filter, threshold=1.0) -> OpeningPopularity
format_popularity_table(result)                       -> str for terminal output
draw_popularity(ax, result)                           -> draws the bar chart
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Optional

import pandas as pd

from .dataset import GameFilter, select_games
from .preprocessing import UNKNOWN_OPENING

if TYPE_CHECKING:  # matplotlib is only needed by callers that draw
    from matplotlib.axes import Axes

#: Minimum share of games (in percent) for an opening to be reported.
DEFAULT_THRESHOLD = 1.0

#: Columns of :attr:`OpeningPopularity.table`.
POPULARITY_COLUMNS: tuple[str, ...] = ("opening", "games", "percentage")


@dataclass(frozen=True)
class OpeningPopularity:
    """Result of :func:`opening_popularity`.

    Attributes:
        table: one row per opening with :data:`POPULARITY_COLUMNS`, most
            popular first, ranked 1..n in the index.
        games_selected: number of games that passed the filter (0 means
            the selection was empty, which is not an error).
        game_filter: the filter that was applied.
        threshold: minimum percentage used.
    """

    table: pd.DataFrame
    games_selected: int
    game_filter: GameFilter
    threshold: float = DEFAULT_THRESHOLD

    @property
    def empty(self) -> bool:
        """True when no opening reached the threshold (or no games matched)."""
        return self.table.empty


def opening_popularity(
    games: pd.DataFrame,
    game_filter: Optional[GameFilter] = None,
    threshold: float = DEFAULT_THRESHOLD,
) -> OpeningPopularity:
    """Percentage of the selected games featuring each opening.

    Args:
        games: data returned by :func:`dataset.load_games`.
        game_filter: time control and inclusive game-rating bounds
            (``None``: all games).
        threshold: keep openings played in at least this percentage of the
            *selected* games.

    Returns:
        An :class:`OpeningPopularity`; its table is empty when no game
        matches the filter.
    """
    game_filter = game_filter or GameFilter()
    selected = select_games(games, game_filter)
    total = len(selected)
    if total == 0:
        table = pd.DataFrame(columns=list(POPULARITY_COLUMNS))
    else:
        counts = selected["opening"].astype(str).value_counts()  # most popular first
        # games without an Opening header count towards the total, but
        # "Unknown" is not an opening, so it is never listed or drawn
        counts = counts.drop(UNKNOWN_OPENING, errors="ignore")
        table = pd.DataFrame({
            "opening": counts.index,
            "games": counts.to_numpy(),
            "percentage": counts.to_numpy() / total * 100,
        })
        table = table[table["percentage"] >= threshold]
        # equal counts: alphabetical, so the order never depends on file order
        table = table.sort_values(["games", "opening"], ascending=[False, True], kind="stable")
        table = table.reset_index(drop=True)
    table.index = range(1, len(table) + 1)
    table.index.name = "rank"
    return OpeningPopularity(table, total, game_filter, threshold)


def format_popularity_table(result: OpeningPopularity) -> str:
    """Render the result as an aligned text table for the terminal."""
    if result.games_selected == 0:
        return f"No games match the selection ({result.game_filter.describe()})."
    header = (f"{result.games_selected:,} games analysed ({result.game_filter.describe()}); "
              f"{len(result.table)} openings played in at least {result.threshold:g}% of them")
    if result.empty:
        return header + "."
    width = max(len("Opening"), *(len(name) for name in result.table["opening"]))
    lines = [header + ":", "", f"{'Rank':>4}  {'Opening':<{width}}  {'Games':>9}  {'Share':>7}",
             f"{'-' * 4}  {'-' * width}  {'-' * 9}  {'-' * 7}"]
    for rank, row in result.table.iterrows():
        lines.append(f"{rank:>4}  {row.opening:<{width}}  {row.games:>9,}  {row.percentage:>6.2f}%")
    return "\n".join(lines)


def draw_popularity(ax: Axes, result: OpeningPopularity) -> None:
    """Draw the opening popularity bar chart onto ``ax``.

    Openings are on the x-axis, the percentage of games on the y-axis.  The
    caller owns the figure and decides whether to show, save or embed it.
    """
    table = result.table
    ax.bar(table["opening"], table["percentage"], color="#4C72B0")
    ax.set_xlabel("Opening")
    ax.set_ylabel("Games featuring the opening (%)")
    ax.set_title(
        f"Openings played in at least {result.threshold:g}% of games\n"
        f"{result.game_filter.describe()} — {result.games_selected:,} games"
    )
    ax.set_ylim(bottom=0)
    ax.tick_params(axis="x", labelrotation=75)
    for label in ax.get_xticklabels():
        label.set_horizontalalignment("right")
    ax.grid(axis="y", alpha=0.3)
    ax.set_axisbelow(True)


__all__ = [
    "DEFAULT_THRESHOLD",
    "OpeningPopularity",
    "POPULARITY_COLUMNS",
    "draw_popularity",
    "format_popularity_table",
    "opening_popularity",
]
