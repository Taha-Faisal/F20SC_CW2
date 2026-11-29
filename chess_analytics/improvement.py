"""Most improved players analysis (requirement 2.3).

A player's improvement within one time control is the post-game rating of
the last game they played minus the pre-game rating of the first game they
played, both taken from games in that time control (lichess keeps separate
ratings per time control, so mixing them would be meaningless).

Public interface
----------------
most_improved(games, time_control, limit=10) -> pandas.DataFrame
format_improvement_table(table)              -> str for terminal output
"""

from __future__ import annotations

import pandas as pd

from .dataset import player_games, validate_time_control
from .errors import InvalidValueError

#: Columns of the table returned by :func:`most_improved`.
IMPROVEMENT_COLUMNS: tuple[str, ...] = (
    "player", "initial_rating", "final_rating", "improvement", "games_played",
)


def most_improved(games: pd.DataFrame, time_control: str, limit: int = 10) -> pd.DataFrame:
    """Return the ``limit`` most improved players in ``time_control``.

    Args:
        games: data returned by :func:`dataset.load_games`.
        time_control: "bullet", "blitz" or "rapid" (case-insensitive).
        limit: number of players to return.

    Returns:
        DataFrame with :data:`IMPROVEMENT_COLUMNS`, most improved first,
        ranked 1..n in the index.  Ties are broken by player name.

    Raises:
        InvalidValueError: bad time control or limit, or no games for it.
    """
    time_control = validate_time_control(time_control)
    if limit < 1:
        raise InvalidValueError("The number of players to show must be at least 1.")

    rows = player_games(games)
    rows = rows[rows["time_control"] == time_control]
    if rows.empty:
        raise InvalidValueError(f"The data contains no {time_control} games.")

    # rows are already chronological, so first()/last() give the first and
    # last game of each player.
    per_player = rows.groupby("player", sort=False).agg(
        initial_rating=("pre_elo", "first"),
        final_rating=("post_elo", "last"),
        games_played=("pre_elo", "size"),
    )
    per_player["improvement"] = per_player["final_rating"] - per_player["initial_rating"]

    table = (
        per_player.reset_index()
        .sort_values(["improvement", "player"], ascending=[False, True], kind="stable")
        .head(limit)
        .reset_index(drop=True)
    )
    table.index = range(1, len(table) + 1)
    table.index.name = "rank"
    return table[list(IMPROVEMENT_COLUMNS)]


def format_improvement_table(table: pd.DataFrame) -> str:
    """Render the result of :func:`most_improved` as an aligned text table."""
    headings = ("Rank", "Player", "Initial", "Final", "Change", "Games")
    body = [
        (str(rank), row.player, str(row.initial_rating), str(row.final_rating),
         f"{row.improvement:+d}", str(row.games_played))
        for rank, row in table.iterrows()
    ]
    widths = [max(len(cells[i]) for cells in [headings, *body]) for i in range(len(headings))]
    # Player name left aligned, everything else right aligned.
    def render(cells: tuple[str, ...]) -> str:
        return "  ".join(
            cell.ljust(width) if i == 1 else cell.rjust(width)
            for i, (cell, width) in enumerate(zip(cells, widths))
        )
    separator = "  ".join("-" * width for width in widths)
    return "\n".join([render(headings), separator, *map(render, body)])
