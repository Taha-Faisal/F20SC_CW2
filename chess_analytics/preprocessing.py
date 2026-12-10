"""Data preprocessing (requirement 2.1).

Converts raw lichess PGN data into the preprocessed CSV format described in
:mod:`chess_analytics.dataset`.  Processing is streaming: one game is held in
memory at a time, so files of any size (including a full month's lichess
dump) can be processed.

Public interface
----------------
classify_time_control(text)  -> "bullet" | "blitz" | "rapid" | None
main_opening_name(text)      -> opening name without its variation
game_record_from_headers(h)  -> GameRecord, raising SkipGame if unusable
preprocess(raw, out, progress_callback=None) -> PreprocessStats
"""

from __future__ import annotations

import csv
import gzip
from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Callable, Iterable, Optional, TextIO

from .dataset import COLUMNS, TIME_CONTROLS, TIMESTAMP_FORMAT
from .errors import DataFileError
from .pgn_reader import iter_game_headers, open_pgn

#: PGN tags read from each game; all others are skipped for speed.
REQUIRED_TAGS = (
    "White", "Black", "WhiteElo", "BlackElo", "WhiteRatingDiff", "BlackRatingDiff",
    "Opening", "TimeControl", "UTCDate", "UTCTime",
)

#: Number of moves used to estimate the game duration.
ESTIMATED_MOVES = 40

#: Half-open ``[low, high)`` estimated-duration bounds (seconds) per category.
TIME_CONTROL_BOUNDS: dict[str, tuple[int, int]] = {
    "bullet": (30, 180),
    "blitz": (180, 480),
    "rapid": (480, 1500),
}

#: Opening name stored when the Opening header is missing or "?".
UNKNOWN_OPENING = "Unknown"

#: How often (in games read) the progress callback is invoked.
PROGRESS_INTERVAL = 10_000

ProgressCallback = Callable[[int, int], None]


class SkipGame(Exception):
    """Raised when a game cannot or should not be kept; ``reason`` explains why."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


@dataclass(frozen=True)
class GameRecord:
    """One preprocessed game.  Field order matches :data:`dataset.COLUMNS`."""

    timestamp: datetime
    time_control: str
    white: str
    black: str
    white_elo: int
    black_elo: int
    white_post_elo: int
    black_post_elo: int
    game_rating: float
    opening: str

    def to_row(self) -> list:
        """Return the record as a CSV row (timestamp formatted as text)."""
        # Built by hand: dataclasses.astuple deep-copies and is ~10x slower.
        return [
            self.timestamp.strftime(TIMESTAMP_FORMAT), self.time_control,
            self.white, self.black, self.white_elo, self.black_elo,
            self.white_post_elo, self.black_post_elo, self.game_rating, self.opening,
        ]


@dataclass
class PreprocessStats:
    """Summary of a preprocessing run."""

    games_read: int = 0
    games_kept: int = 0
    skipped: Counter = field(default_factory=Counter)

    @property
    def games_skipped(self) -> int:
        """Total number of games that were not written to the output."""
        return sum(self.skipped.values())

    def summary(self) -> str:
        """Human readable multi-line summary of the run."""
        lines = [
            f"Games read:    {self.games_read}",
            f"Games kept:    {self.games_kept}",
            f"Games skipped: {self.games_skipped}",
        ]
        for reason, count in self.skipped.most_common():
            lines.append(f"  - {reason}: {count}")
        return "\n".join(lines)


def classify_time_control(time_control: str) -> Optional[str]:
    """Classify a lichess ``TimeControl`` header value.

    The estimated duration is ``initial + 40 * increment`` seconds.

    Returns:
        "bullet", "blitz" or "rapid", or ``None`` if the game falls outside
        those categories (e.g. classical, ultrabullet or correspondence "-").

    Raises:
        ValueError: if the value is not of the form ``initial+increment``.
    """
    initial_text, separator, increment_text = time_control.strip().partition("+")
    if not separator:
        raise ValueError(f"bad TimeControl {time_control!r}")
    initial = int(initial_text)
    increment = int(increment_text)
    if initial < 0 or increment < 0:
        raise ValueError(f"bad TimeControl {time_control!r}")
    duration = initial + ESTIMATED_MOVES * increment
    for name, (low, high) in TIME_CONTROL_BOUNDS.items():
        if low <= duration < high:
            return name
    return None


def main_opening_name(opening: Optional[str]) -> str:
    """Strip the variation from an opening name.

    >>> main_opening_name("Caro-Kann Defense: Hillbilly Attack")
    'Caro-Kann Defense'
    """
    if not opening or opening.strip() in ("", "?"):
        return UNKNOWN_OPENING
    return opening.split(":", 1)[0].strip()


def _parse_int(headers: dict[str, str], name: str, default: Optional[int] = None) -> int:
    """Read an integer header, raising SkipGame if missing or malformed."""
    value = headers.get(name)
    if value in (None, "", "?", "-"):
        if default is not None:
            return default
        raise SkipGame(f"missing {name}")
    try:
        return int(value)
    except ValueError:
        raise SkipGame(f"malformed {name}") from None


def _parse_timestamp(headers: dict[str, str]) -> datetime:
    """Combine UTCDate and UTCTime into one datetime, raising SkipGame on error."""
    date, time = headers.get("UTCDate"), headers.get("UTCTime")
    if not date or not time:
        raise SkipGame("missing UTCDate/UTCTime")
    # lichess dates look like "2026.08.01"; fromisoformat is much faster than strptime.
    try:
        if len(date) != 10 or len(time) != 8:
            raise ValueError
        return datetime.fromisoformat(f"{date.replace('.', '-')}T{time}")
    except ValueError:
        raise SkipGame("malformed UTCDate/UTCTime") from None


def game_record_from_headers(headers: dict[str, str]) -> GameRecord:
    """Build a :class:`GameRecord` from one game's PGN headers.

    Missing ``WhiteRatingDiff``/``BlackRatingDiff`` (lichess omits them for
    some games) are treated as 0, i.e. the rating did not change.

    Raises:
        SkipGame: if the game is not bullet/blitz/rapid or a required header
            is missing or malformed.
    """
    try:
        category = classify_time_control(headers.get("TimeControl", ""))
    except ValueError:
        raise SkipGame("non-standard TimeControl") from None
    if category is None:
        raise SkipGame("time control not bullet/blitz/rapid")

    white, black = headers.get("White"), headers.get("Black")
    if not white or not white.strip() or not black or not black.strip():
        raise SkipGame("missing player name")

    white_elo = _parse_int(headers, "WhiteElo")
    black_elo = _parse_int(headers, "BlackElo")
    white_diff = _parse_int(headers, "WhiteRatingDiff", default=0)
    black_diff = _parse_int(headers, "BlackRatingDiff", default=0)

    return GameRecord(
        timestamp=_parse_timestamp(headers),
        time_control=category,
        white=white,
        black=black,
        white_elo=white_elo,
        black_elo=black_elo,
        white_post_elo=white_elo + white_diff,
        black_post_elo=black_elo + black_diff,
        game_rating=(white_elo + black_elo) / 2,
        opening=main_opening_name(headers.get("Opening")),
    )


def process_headers(
    games: Iterable[dict[str, str]],
    writer: "csv._writer",
    progress_callback: Optional[ProgressCallback] = None,
) -> PreprocessStats:
    """Convert a stream of header dicts and write kept games as CSV rows."""
    stats = PreprocessStats()
    for headers in games:
        stats.games_read += 1
        try:
            record = game_record_from_headers(headers)
        except SkipGame as skip:
            stats.skipped[skip.reason] += 1
        else:
            writer.writerow(record.to_row())
            stats.games_kept += 1
        if progress_callback and stats.games_read % PROGRESS_INTERVAL == 0:
            progress_callback(stats.games_read, stats.games_kept)
    return stats


def _open_output(path: Path) -> TextIO:
    """Open the output file, gzip-compressing it if the name ends in ``.gz``."""
    if path.suffix == ".gz":
        return gzip.open(path, "wt", encoding="utf-8", newline="")
    return open(path, "w", encoding="utf-8", newline="")


def preprocess(
    raw_path: str | Path,
    out_path: str | Path,
    progress_callback: Optional[ProgressCallback] = None,
) -> PreprocessStats:
    """Preprocess a raw lichess PGN file into the CSV format.

    Args:
        raw_path: lichess data, plain PGN or Zstandard compressed.
        out_path: destination CSV file (``.csv.gz`` is gzip compressed).
        progress_callback: optional ``f(games_read, games_kept)`` called
            every :data:`PROGRESS_INTERVAL` games, e.g. to update a GUI.

    Returns:
        Statistics on how many games were read, kept and skipped.

    Raises:
        DataFileError: input unreadable/not PGN, or output not writable.
    """
    raw_path, out_path = Path(raw_path), Path(out_path)
    if raw_path.resolve() == out_path.resolve():
        raise DataFileError("The output file must be different from the input file.")

    try:
        # Create the output folder if needed, e.g. processed/ on a fresh clone.
        out_path.parent.mkdir(parents=True, exist_ok=True)
        # Write to a temporary file before replacing the destination.
        with TemporaryDirectory(dir=out_path.parent) as temp_dir:
            temp_path = Path(temp_dir) / out_path.name
            with open_pgn(raw_path) as stream, _open_output(temp_path) as output:
                writer = csv.writer(output)
                writer.writerow(COLUMNS)
                stats = process_headers(iter_game_headers(stream, REQUIRED_TAGS), writer, progress_callback)

            if stats.games_read == 0:
                raise DataFileError(f"No PGN games found in {raw_path}; is it a lichess PGN file?")

            temp_path.replace(out_path)
    except OSError as exc:
        raise DataFileError(f"Error writing {out_path}: {exc.strerror or exc}") from exc

    return stats


__all__ = [
    "GameRecord",
    "PreprocessStats",
    "SkipGame",
    "TIME_CONTROLS",
    "classify_time_control",
    "game_record_from_headers",
    "main_opening_name",
    "preprocess",
]
