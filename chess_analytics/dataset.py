"""Preprocessed data format and loader: the shared interface for all analyses.

Preprocessed file format
------------------------
A UTF-8 CSV file (optionally gzip compressed, when named ``*.gz``) with a
header row and one row per game, in the same order as in the raw lichess
data (which is chronological).  Columns, in order:

================  =======  ==================================================
column            type     meaning
================  =======  ==================================================
timestamp         text     ``YYYY-MM-DD HH:MM:SS`` (UTC), UTCDate + UTCTime
time_control      text     ``bullet``, ``blitz`` or ``rapid``
white             text     name of the player with the white pieces
black             text     name of the player with the black pieces
white_elo         int      white's pre-game rating (WhiteElo)
black_elo         int      black's pre-game rating (BlackElo)
white_post_elo    int      white's post-game rating (WhiteElo + WhiteRatingDiff)
black_post_elo    int      black's post-game rating (BlackElo + BlackRatingDiff)
game_rating       float    average of white_elo and black_elo
opening           text     main opening name, variation removed
================  =======  ==================================================

CSV was chosen because it is human readable, streams well while writing,
and loads quickly into pandas.

Public interface
----------------
load_games(path)              -> pandas.DataFrame of games (validated)
player_games(games)           -> one row per (game, player) — "long" format
list_players(games)           -> sorted list of all player names
list_openings(games)          -> sorted list of all opening names
validate_time_control(value)  -> normalised time control or InvalidValueError
resolve_player_name(games, n) -> the exact name as stored, or InvalidValueError
GameFilter(tc, min, max)      -> validated time control / game rating filter
select_games(games, filter)   -> the games that pass a GameFilter
"""

from __future__ import annotations

import difflib
import zlib
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

import pandas as pd

from .errors import DataFileError, InvalidValueError

#: Time control categories kept by the preprocessing step.
TIME_CONTROLS: tuple[str, ...] = ("bullet", "blitz", "rapid")

#: Format of the timestamp column.
TIMESTAMP_FORMAT = "%Y-%m-%d %H:%M:%S"

#: Column order of the preprocessed CSV file.
COLUMNS: tuple[str, ...] = (
    "timestamp",
    "time_control",
    "white",
    "black",
    "white_elo",
    "black_elo",
    "white_post_elo",
    "black_post_elo",
    "game_rating",
    "opening",
)

_INT_COLUMNS = ("white_elo", "black_elo", "white_post_elo", "black_post_elo")

#: Columns of the per-player table returned by :func:`player_games`.
PLAYER_COLUMNS: tuple[str, ...] = (
    "game_index",
    "timestamp",
    "time_control",
    "player",
    "colour",
    "pre_elo",
    "post_elo",
    "opening",
)


def load_games(path: str | Path) -> pd.DataFrame:
    """Load and validate a preprocessed data file.

    Returns:
        DataFrame with the columns of :data:`COLUMNS`; ``timestamp`` is a
        datetime column, ``time_control`` and ``opening`` are categoricals,
        and the index is the game's position in the file.

    Raises:
        DataFileError: if the file is missing, unreadable, or not in the
            preprocessed format (wrong columns, bad values...).
    """
    path = Path(path)
    if not path.is_file():
        raise DataFileError(f"Data file not found: {path}")
    try:
        games = pd.read_csv(
            path,
            dtype={"white": str, "black": str, "opening": "category", "time_control": "category"},
            keep_default_na=False,  # a player called "NA" or "null" is a real name
        )
    except (pd.errors.ParserError, pd.errors.EmptyDataError) as exc:
        raise DataFileError(f"{path} is not a valid preprocessed CSV file: {exc}") from exc
    except (OSError, UnicodeDecodeError, EOFError, zlib.error, ValueError) as exc:
        raise DataFileError(f"Cannot read {path} (is it a preprocessed CSV file?): {exc}") from exc

    _validate(games, path)
    return games


def _validate(games: pd.DataFrame, path: Path) -> None:
    """Check columns and convert types in place, raising DataFileError on problems."""
    missing = [column for column in COLUMNS if column not in games.columns]
    if missing:
        raise DataFileError(
            f"{path} is not a preprocessed data file (missing columns: {', '.join(missing)}). "
            "Did you pass a raw lichess file? Preprocess it first with --raw-data/--outfile."
        )
    try:
        games["timestamp"] = pd.to_datetime(games["timestamp"], format=TIMESTAMP_FORMAT)
        if games["timestamp"].isna().any():
            raise ValueError("missing timestamp")

        for column in _INT_COLUMNS:
            ratings = pd.to_numeric(games[column], errors="raise")
            if (ratings.isna().any() or (ratings % 1 != 0).any()
                    or (ratings < -2**63).any() or (ratings >= 2**63).any()):
                raise ValueError(f"{column} must contain whole numbers within the integer range")
            games[column] = ratings.astype("int64")
        games["game_rating"] = pd.to_numeric(games["game_rating"], errors="raise").astype(float)
        if (games["game_rating"].isna().any()
                or games["game_rating"].isin([float("inf"), float("-inf")]).any()):
            raise ValueError("game ratings must be finite numbers")
    except (ValueError, TypeError, OverflowError) as exc:
        raise DataFileError(f"{path} contains incorrectly formatted data: {exc}") from exc

    bad_controls = set(games["time_control"].astype(str)) - set(TIME_CONTROLS)
    if bad_controls:
        raise DataFileError(
            f"{path} contains unknown time controls: {', '.join(sorted(bad_controls))}"
        )
    for column in ("white", "black"):
        if games[column].isna().any() or (games[column].str.strip() == "").any():
            raise DataFileError(f"{path} contains games with an empty player name")

    # Check the average of both pre-game ratings.
    expected_rating = (games["white_elo"].astype(float) + games["black_elo"]) / 2
    if (games["game_rating"] != expected_rating).any():
        raise DataFileError(f"{path} contains incorrect average game ratings")


def player_games(games: pd.DataFrame) -> pd.DataFrame:
    """Return one row per player per game ("long" format).

    Useful for any per-player analysis: each game contributes a ``white``
    row and a ``black`` row with that player's pre/post-game ratings.
    Rows are ordered by (timestamp, game_index), i.e. chronologically with
    ties kept in file order.
    """
    def side(colour: str) -> pd.DataFrame:
        return pd.DataFrame({
            "game_index": games.index,
            "timestamp": games["timestamp"],
            "time_control": games["time_control"],
            "player": games[colour],
            "colour": colour,
            "pre_elo": games[f"{colour}_elo"],
            "post_elo": games[f"{colour}_post_elo"],
            "opening": games["opening"],
        })

    rows = pd.concat([side("white"), side("black")], ignore_index=True)
    return rows.sort_values(["timestamp", "game_index"], kind="stable").reset_index(drop=True)


def list_players(games: pd.DataFrame) -> list[str]:
    """All distinct player names in the data, sorted case-insensitively."""
    names = pd.unique(pd.concat([games["white"], games["black"]]))
    return sorted(names, key=str.casefold)


def list_openings(games: pd.DataFrame) -> list[str]:
    """All distinct opening names in the data, sorted alphabetically."""
    return sorted(games["opening"].astype(str).unique())


def validate_time_control(value: str) -> str:
    """Normalise a time control name, raising InvalidValueError if unknown."""
    normalised = value.strip().lower()
    if normalised not in TIME_CONTROLS:
        raise InvalidValueError(
            f"Unknown time control {value!r}. Choose one of: {', '.join(TIME_CONTROLS)}."
        )
    return normalised


def resolve_player_name(games: pd.DataFrame, name: str) -> str:
    """Return the player's name exactly as stored in the data.

    Lichess user names are case-insensitive, so a unique case-insensitive
    match is accepted.

    Raises:
        InvalidValueError: if no such player exists; the message suggests
            close matches when there are any.
    """
    players = list_players(games)
    if name in players:
        return name
    matches = [player for player in players if player.casefold() == name.casefold()]
    if len(matches) == 1:
        return matches[0]
    suggestions = difflib.get_close_matches(name, players, n=3)
    hint = f" Did you mean: {', '.join(suggestions)}?" if suggestions else ""
    raise InvalidValueError(f"Player {name!r} does not appear in the data.{hint}")


@dataclass(frozen=True)
class GameFilter:
    """Restrictions on which games an analysis looks at (2.2 design, shared).

    ``None`` means "no restriction".  Rating bounds are inclusive and apply to
    the game rating (average pre-game rating of the two players), so
    ``GameFilter(min_rating=1500, max_rating=1800)`` keeps
    1500 <= game_rating <= 1800.

    Raises:
        InvalidValueError: unknown time control, or min_rating > max_rating.
    """

    time_control: Optional[str] = None
    min_rating: Optional[int] = None
    max_rating: Optional[int] = None

    def __post_init__(self) -> None:
        if self.time_control is not None:
            # frozen dataclass: assign the normalised value ("Blitz" -> "blitz")
            object.__setattr__(self, "time_control", validate_time_control(self.time_control))
        if (self.min_rating is not None and self.max_rating is not None
                and self.min_rating > self.max_rating):
            raise InvalidValueError(
                f"The minimum rating ({self.min_rating}) is greater than "
                f"the maximum rating ({self.max_rating})."
            )

    def describe(self) -> str:
        """Short human-readable summary, e.g. ``"blitz, rating 1500-1800"``."""
        time_control = self.time_control or "all time controls"
        if self.min_rating is None and self.max_rating is None:
            rating = "all ratings"
        elif self.max_rating is None:
            rating = f"rating \u2265 {self.min_rating}"
        elif self.min_rating is None:
            rating = f"rating \u2264 {self.max_rating}"
        else:
            rating = f"rating {self.min_rating}\u2013{self.max_rating}"
        return f"{time_control}, {rating}"


def select_games(games: pd.DataFrame, game_filter: GameFilter) -> pd.DataFrame:
    """Return the games that pass ``game_filter`` (filter before aggregating)."""
    mask = pd.Series(True, index=games.index)
    if game_filter.time_control is not None:
        mask &= games["time_control"] == game_filter.time_control
    if game_filter.min_rating is not None:
        mask &= games["game_rating"] >= game_filter.min_rating
    if game_filter.max_rating is not None:
        mask &= games["game_rating"] <= game_filter.max_rating
    return games[mask]
