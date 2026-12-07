"""Section 2.2 - Opening popularity.

Works on the preprocessed data produced by Section 2.1 (see
:mod:`chess_analytics.dataset` for the format), loaded with
:func:`chess_analytics.dataset.load_games`.

The module is split into layers so the same core is reused by the CLI and
by the GUI (Section 2.5):

    GameFilter            the user's time control / rating selection
    opening_popularity()  DataFrame + filter -> pandas Series of percentages
    draw_popularity()     Series -> bars drawn on a matplotlib Axes

Integration notes (when merged into the shared package):
* the standalone ``load_games``/``DataFileError`` were replaced by the shared
  :func:`dataset.load_games` and :mod:`errors` classes, so the CLI and GUI
  report problems the same way as the other sections;
* an invalid filter raises :class:`InvalidValueError` (a ``ChessAppError``);
* games whose opening header was missing (stored as ``Unknown`` by 2.1) still
  count towards the total, but ``Unknown`` is never shown as an opening.
"""

from __future__ import annotations

from dataclasses import dataclass

import pandas as pd
from matplotlib.axes import Axes

from .dataset import TIME_CONTROLS
from .errors import InvalidValueError
from .preprocessing import UNKNOWN_OPENING

DEFAULT_THRESHOLD = 1.0  # percent of games, as required by the spec


@dataclass(frozen=True)
class GameFilter:
    """User-selected restrictions. None means 'no restriction'.

    Rating bounds are inclusive on both sides: min_rating <= rating <= max_rating.
    """

    time_control: str | None = None
    min_rating: int | None = None
    max_rating: int | None = None

    def __post_init__(self) -> None:
        if self.time_control is not None and self.time_control not in TIME_CONTROLS:
            raise InvalidValueError(
                f"Unknown time control '{self.time_control}'. "
                f"Choose one of: {', '.join(TIME_CONTROLS)}."
            )
        if (
            self.min_rating is not None
            and self.max_rating is not None
            and self.min_rating > self.max_rating
        ):
            raise InvalidValueError(
                f"Minimum rating ({self.min_rating}) is greater than "
                f"maximum rating ({self.max_rating})."
            )

    def describe(self) -> str:
        """Human-readable summary, used in chart titles and messages."""
        tc = self.time_control or "all time controls"
        if self.min_rating is None and self.max_rating is None:
            rating = "all ratings"
        elif self.max_rating is None:
            rating = f"rating ≥ {self.min_rating}"
        elif self.min_rating is None:
            rating = f"rating ≤ {self.max_rating}"
        else:
            rating = f"rating {self.min_rating}–{self.max_rating}"
        return f"{tc}, {rating}"


def select_games(games: pd.DataFrame, game_filter: GameFilter) -> pd.DataFrame:
    """Apply the time-control and rating filters (filter before aggregating)."""
    mask = pd.Series(True, index=games.index)
    if game_filter.time_control is not None:
        mask &= games["time_control"] == game_filter.time_control
    if game_filter.min_rating is not None:
        mask &= games["game_rating"] >= game_filter.min_rating
    if game_filter.max_rating is not None:
        mask &= games["game_rating"] <= game_filter.max_rating
    return games[mask]


def opening_popularity(
    games: pd.DataFrame,
    game_filter: GameFilter = GameFilter(),
    threshold: float = DEFAULT_THRESHOLD,
) -> tuple[pd.Series, int]:
    """Percentage of selected games featuring each opening.

    Returns (shares, total_games): shares is a Series indexed by opening
    name, most popular first, keeping only openings played in at least
    `threshold` percent of the selected games. total_games is the number
    of games that matched the filter (0 means an empty selection).
    """
    selected = select_games(games, game_filter)
    if selected.empty:
        return pd.Series(dtype=float, name="percentage"), 0

    # value_counts also lists openings with 0 games (categorical dtype);
    # the threshold below removes them.
    shares = selected["opening"].value_counts(normalize=True, sort=True) * 100
    shares.index = shares.index.astype(str)
    shares = shares.drop(UNKNOWN_OPENING, errors="ignore")  # not a real opening
    shares = shares[shares >= threshold]
    shares.name = "percentage"
    return shares, len(selected)


def draw_popularity(
    ax: Axes, shares: pd.Series, game_filter: GameFilter, total_games: int
) -> None:
    """Draw the bar chart onto an existing Axes.

    Taking an Axes (instead of calling plt.show() here) lets the CLI use a
    pyplot window and the GUI embed the same chart in a Tk canvas.
    """
    ax.bar(shares.index, shares.values, color="#4C72B0")
    ax.set_xlabel("Opening")
    ax.set_ylabel("Games featuring the opening (%)")
    ax.set_title(
        f"Openings played in at least {DEFAULT_THRESHOLD:g}% of games\n"
        f"{game_filter.describe()} — {total_games:,} games"
    )
    ax.set_ylim(bottom=0)
    ax.tick_params(axis="x", labelrotation=75)
    for label in ax.get_xticklabels():
        label.set_horizontalalignment("right")
    ax.grid(axis="y", alpha=0.3)
