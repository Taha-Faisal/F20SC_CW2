"""Player similarity analysis (requirement 2.4).

Compares players based on their time format preferences
and favourite openings when playing with black pieces.

Modular design
--------------
A similarity metric is any function ``metric(rows, target) -> Series``
that returns one distance per player (smaller means more similar).
:func:`most_similar` does the ranking for every metric, and
:data:`METRICS` is the single list of metrics offered to the user: the CLI
creates one ``--<key>`` flag per entry and the GUI one radio button per
entry. Adding a metric therefore means writing its function and adding one
:class:`SimilarityMetric` to :data:`METRICS`; no other code changes.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Callable

import pandas as pd

from .dataset import (
    COLUMNS,
    TIME_CONTROLS,
    player_games,
    resolve_player_name
)
from .errors import InvalidValueError


def time_format_percentages(rows: pd.DataFrame) -> pd.DataFrame:
    """Calculate each player's percentage of games in each time format.

    Args:
        rows: Individual player records from player_games().

    Returns:
        DataFrame containing bullet, blitz and rapid percentages
        for each player.
    """
    # Count games played by each player in each time format.
    counts = rows.groupby(
        ["player", "time_control"], observed=True
    ).size().unstack(fill_value=0)

    # Include all three time formats, even if some are missing.
    counts = counts.reindex(
        columns=TIME_CONTROLS, fill_value=0
    )

    # Calculate the total number of games for each player.
    totals = counts.sum(axis=1)

    # Convert game counts into percentages.
    percentages = counts.div(totals, axis=0) * 100

    return percentages


def time_format_distances(
    rows: pd.DataFrame, target: str
) -> pd.Series:
    """Calculate time format distances from a selected player.

    Args:
        rows: Individual player records from player_games().
        target: Name of the selected player.

    Returns:
        Series containing the Euclidean distance for each player.
        Smaller distances indicate greater similarity.

    Raises:
        InvalidValueError: If the selected player has no time format data.
    """
    # Calculate time format percentages for all players.
    percentages = time_format_percentages(rows)

    # Check whether the selected player has time format data.
    if target not in percentages.index:
        raise InvalidValueError(
            f"Player {target!r} has no time format data."
        )

    # Get the percentages of the selected player.
    target_percentages = percentages.loc[target]

    # Calculate the difference in each time format.
    differences = percentages - target_percentages

    # Square the differences and add them together.
    squared_distances = differences.pow(2).sum(axis=1)

    # Calculate the square root to obtain Euclidean distances.
    distances = squared_distances.pow(0.5)

    return distances


def black_opening_preferences(
    rows: pd.DataFrame
) -> pd.DataFrame:
    """Find each player's favourite opening when playing as black.

    Args:
        rows: Individual player records from player_games().

    Returns:
        DataFrame containing each player's favourite black
        opening, game count and opening percentage.
    """
    # Keep only games played using black pieces.
    black_games = rows[rows["colour"] == "black"]

    # Count how often each player uses each opening.
    counts = black_games.groupby(
        ["player", "opening"], observed=True
    ).size().reset_index(name="count")

    # Calculate the total number of black games per player.
    totals = counts.groupby("player")["count"].transform("sum")

    # Calculate the percentage of games using each opening.
    counts["percentage"] = counts["count"] / totals * 100

    # Convert opening names to strings for alphabetical sorting.
    counts["opening"] = counts["opening"].astype("string")

    # Sort openings by frequency, resolving ties alphabetically.
    counts = counts.sort_values(
        ["count", "opening"],
        ascending=[False, True]
    )

    # Keep only the most frequently used opening for each player.
    favourites = counts.drop_duplicates("player")

    return favourites.set_index("player")


def black_opening_distances(
    rows: pd.DataFrame, target: str
) -> pd.Series:
    """Compare players with the same favourite black opening.

    Args:
        rows: Individual player records from player_games().
        target: Name of the selected player.

    Returns:
        Series containing absolute percentage differences
        for players with the same favourite black opening.

    Raises:
        InvalidValueError: If the selected player has not
            played any games using black pieces.
    """
    # Calculate the favourite black opening for every player.
    favourites = black_opening_preferences(rows)

    # Check whether the selected player has played as black.
    if target not in favourites.index:
        raise InvalidValueError(
            f"Player {target!r} has no games as black."
        )

    # Retrieve the selected player's opening preferences.
    chosen = favourites.loc[target]

    # Keep players with the same favourite black opening.
    matching = favourites[
        favourites["opening"] == chosen["opening"]
    ]

    # Calculate the absolute difference in percentages.
    distances = (
        matching["percentage"] - chosen["percentage"]
    ).abs()

    return distances


def most_similar(
    games: pd.DataFrame,
    name: str,
    metric: Callable[[pd.DataFrame, str], pd.Series],
    limit: int = 10
) -> pd.DataFrame:
    """Return the most similar players using a supplied metric.

    Args:
        games: DataFrame containing preprocessed chess games.
        name: Name of the selected player.
        metric: Function used to calculate similarity distances.
        limit: Maximum number of players to return.

    Returns:
        DataFrame indexed by rank (1..n) with the columns ``player``,
        ``distance`` and ``games_played``. Equal distances are ordered
        by games played (most first), then by name.

    Raises:
        InvalidValueError: If the input data or limit is invalid,
            the selected player does not exist, or the selected
            player cannot be compared using the metric.
    """
    # Check that the ranking limit is a positive integer.
    if type(limit) is not int or limit < 1:
        raise InvalidValueError(
            "The number of players to show must be a positive integer."
        )

    # Check that the dataset contains the required columns and games.
    missing = [column for column in COLUMNS if column not in games.columns]
    if missing:
        raise InvalidValueError(
            f"Missing game columns: {', '.join(missing)}"
        )
    if games.empty:
        raise InvalidValueError("The dataset contains no games.")

    # Find the selected player.
    target = resolve_player_name(games, name)

    # Convert games into individual player records.
    rows = player_games(games)

    # Calculate distances using the supplied metric.
    distances = metric(rows, target)

    # Remove the selected player from the results.
    distances = distances.drop(index=target, errors="ignore")

    # Convert the distances into a table.
    results = distances.rename_axis("player").reset_index(
        name="distance"
    )

    # Add how many games each player has in the data. Many players in the
    # sampled lichess files have only one or two games, so several players
    # can share the same distance (often 0.00). Among equal distances, the
    # player with more games is the more reliable match, so they rank first.
    games_played = rows.groupby("player").size()
    results["games_played"] = (
        results["player"].map(games_played).fillna(0).astype(int)
    )

    # Sort by distance, then most games first, then name (repeatable order).
    results = results.sort_values(
        ["distance", "games_played", "player"],
        ascending=[True, False, True]
    )

    # Keep only the requested number of players.
    results = results.head(limit).reset_index(drop=True)

    # Assign ranking numbers starting from one.
    results.index = range(1, len(results) + 1)
    results.index.name = "rank"

    return results

def format_similarity_table(table: pd.DataFrame) -> str:
    """Render the result of :func:`most_similar` as an aligned text table.

    Uses the same layout as the CLI's other result tables.
    """
    headings = ("Rank", "Player", "Distance", "Games")
    body = [
        (str(rank), str(row.player), f"{row.distance:.2f}",
         str(row.games_played))
        for rank, row in table.iterrows()
    ]
    widths = [
        max(len(cells[i]) for cells in [headings, *body])
        for i in range(len(headings))
    ]

    # Player name left aligned, everything else right aligned.
    def render(cells: tuple[str, ...]) -> str:
        return "  ".join(
            cell.ljust(width) if i == 1 else cell.rjust(width)
            for i, (cell, width) in enumerate(zip(cells, widths))
        )

    separator = "  ".join("-" * width for width in widths)
    return "\n".join([render(headings), separator, *map(render, body)])


@dataclass(frozen=True)
class SimilarityMetric:
    """One similarity metric as offered in the CLI and the GUI.

    Attributes:
        key: CLI flag without the leading dashes, e.g. ``time-formats``.
        label: Short name shown next to the GUI radio button.
        help: One-line description for ``cw2.py --help``.
        explanation: Shown under the results; ``{player}`` is replaced by
            the selected player's name.
        distances: The metric function, ``metric(rows, target) -> Series``.
    """

    key: str
    label: str
    help: str
    explanation: str
    distances: Callable[[pd.DataFrame, str], pd.Series]


#: Every similarity metric, keyed by its CLI flag name. The CLI and the GUI
#: both build their choices from this, so a new metric is added here only.
METRICS: dict[str, SimilarityMetric] = {
    metric.key: metric
    for metric in (
        SimilarityMetric(
            key="time-formats",
            label="Time format preferences (bullet / blitz / rapid mix)",
            help="compare players by time format preferences",
            explanation=(
                "Players with the most similar mix of bullet, blitz and "
                "rapid games to {player}. Distance in percentage points "
                "(0 = identical); ties are ordered by games played."
            ),
            distances=time_format_distances,
        ),
        SimilarityMetric(
            key="black-openings",
            label="Favourite opening as black",
            help="compare players by favourite black openings",
            explanation=(
                "Players whose favourite opening as black is the same as "
                "{player}'s. Distance = difference in how often they play "
                "it (percentage points); ties are ordered by games played."
            ),
            distances=black_opening_distances,
        ),
    )
}
