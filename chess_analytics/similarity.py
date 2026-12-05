"""Player similarity analysis (requirement 2.4).

Compares players based on their time format preferences
and favourite openings when playing with black pieces.
"""

from __future__ import annotations

from typing import Callable

import pandas as pd

from .dataset import (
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
    """
    # Calculate time format percentages for all players.
    percentages = time_format_percentages(rows)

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
        DataFrame containing ranked player names and distances.

    Raises:
        InvalidValueError: If the selected player does not exist
            or cannot be compared using the selected metric.
    """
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

    # Sort players from smallest to largest distance.
    results = results.sort_values(["distance", "player"])

    # Keep only the requested number of players.
    results = results.head(limit).reset_index(drop=True)

    # Assign ranking numbers starting from one.
    results.index = range(1, len(results) + 1)
    results.index.name = "rank"

    return results