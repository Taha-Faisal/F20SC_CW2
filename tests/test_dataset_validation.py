"""Unit tests for invalid values in preprocessed CSV files."""

import csv
import unittest

from chess_analytics.dataset import COLUMNS, load_games
from chess_analytics.errors import DataFileError
from test_cw2 import TempDirTestCase


class DatasetValidationTests(TempDirTestCase):
    """Check that malformed game records are rejected."""

    def make_csv(self, **changes):
        """Write a valid game with the supplied column changes."""
        row = dict(zip(COLUMNS, [
            "2026-08-01 00:00:01", "bullet", "NA", "Bob",
            1500, 1601, 1505, 1596, 1550.5, "Modern Defense"
        ]))
        row.update(changes)

        path = self.tmp / "games.csv"
        with path.open("w", encoding="utf-8", newline="") as file:
            writer = csv.DictWriter(file, fieldnames=COLUMNS)
            writer.writeheader()
            writer.writerow(row)
        return path

    def test_fractional_ratings(self):
        """Reject fractional values in integer rating columns."""
        for column in ("white_elo", "black_elo", "white_post_elo", "black_post_elo"):
            with self.subTest(column=column):
                with self.assertRaisesRegex(DataFileError, "whole numbers"):
                    load_games(self.make_csv(**{column: 1500.5}))

    def test_missing_timestamp(self):
        """Reject a missing game timestamp."""
        with self.assertRaisesRegex(DataFileError, "missing timestamp"):
            load_games(self.make_csv(timestamp=""))

    def test_invalid_game_rating(self):
        """Reject missing and infinite game ratings."""
        for value in ("", "inf", "-inf"):
            with self.subTest(value=value):
                with self.assertRaises(DataFileError):
                    load_games(self.make_csv(game_rating=value))

    def test_blank_player_name(self):
        """Reject empty and whitespace-only player names."""
        for column in ("white", "black"):
            for value in ("", "   "):
                with self.subTest(column=column, value=value):
                    with self.assertRaisesRegex(DataFileError, "empty player name"):
                        load_games(self.make_csv(**{column: value}))

    def test_incorrect_average(self):
        """Reject an incorrect average of the pre-game ratings."""
        with self.assertRaisesRegex(DataFileError, "incorrect average game ratings"):
            load_games(self.make_csv(game_rating=1600))

    def test_valid_game(self):
        """Accept a valid fractional average and a player named NA."""
        games = load_games(self.make_csv())
        self.assertEqual(len(games), 1)
        self.assertEqual(games.iloc[0]["white"], "NA")
        self.assertEqual(games.iloc[0]["game_rating"], 1550.5)


if __name__ == "__main__":
    unittest.main()
