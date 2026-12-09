"""Unit tests for safe preprocessing output."""

import unittest
from unittest.mock import patch

from chess_analytics.dataset import load_games
from chess_analytics.errors import DataFileError
from chess_analytics.preprocessing import preprocess
from test_cw2 import TempDirTestCase, pgn_game


class SafeOutputTests(TempDirTestCase):
    """Check that failed preprocessing cannot overwrite existing data."""

    def test_invalid_input_preserves_output(self):
        """Keep the existing file when no PGN games are found."""
        raw = self.write("invalid.pgn", "not a chess game")
        output = self.write("out.csv", "original data")
        with self.assertRaises(DataFileError):
            preprocess(raw, output)
        self.assertEqual(output.read_text(), "original data")
        self.assertEqual(set(self.tmp.iterdir()), {raw, output})

    def test_write_failure_preserves_output(self):
        """Keep the existing file if writing fails during processing."""
        raw = self.write("raw.pgn", pgn_game("a", "b", 1500, 1500, 0, 0))
        output = self.write("out.csv", "original data")
        with patch("chess_analytics.preprocessing.process_headers",
                   side_effect=OSError("Disk full")):
            with self.assertRaisesRegex(DataFileError, "Disk full"):
                preprocess(raw, output)
        self.assertEqual(output.read_text(), "original data")
        self.assertEqual(set(self.tmp.iterdir()), {raw, output})

    def test_replace_failure_preserves_output(self):
        """Report a failed replacement without removing existing data."""
        raw = self.write("raw.pgn", pgn_game("a", "b", 1500, 1500, 0, 0))
        output = self.write("out.csv", "original data")
        with patch("chess_analytics.preprocessing.Path.replace",
                   side_effect=PermissionError("Access denied")):
            with self.assertRaisesRegex(DataFileError, "Access denied"):
                preprocess(raw, output)
        self.assertEqual(output.read_text(), "original data")
        self.assertEqual(set(self.tmp.iterdir()), {raw, output})

    def test_failed_input_creates_no_output(self):
        """Do not leave a partial CSV when processing fails."""
        raw = self.write("invalid.pgn", "not a chess game")
        output = self.tmp / "out.csv"
        with self.assertRaises(DataFileError):
            preprocess(raw, output)
        self.assertFalse(output.exists())
        self.assertEqual(set(self.tmp.iterdir()), {raw})

    def test_success_replaces_output(self):
        """Replace existing CSV and gzip output only after successful processing."""
        raw = self.write("raw.pgn", pgn_game("a", "b", 1500, 1500, 0, 0))
        for filename in ("out.csv", "out.csv.gz"):
            with self.subTest(filename=filename):
                output = self.write(filename, "original data")
                stats = preprocess(raw, output)
                self.assertEqual(stats.games_kept, 1)
                self.assertEqual(len(load_games(output)), 1)
                output.unlink()
        self.assertEqual(set(self.tmp.iterdir()), {raw})


if __name__ == "__main__":
    unittest.main()
