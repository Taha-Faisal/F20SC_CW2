"""Unit tests for raw PGN validation."""

import contextlib
import io
import unittest
import zipfile
from unittest.mock import patch

from chess_analytics import cli
from chess_analytics.errors import DataFileError
from chess_analytics.pgn_reader import open_pgn
from chess_analytics.preprocessing import classify_time_control, preprocess
from test_cw2 import TempDirTestCase, pgn_game


class RawDataValidationTests(TempDirTestCase):
    """Check invalid raw files and game metadata."""

    def test_zip_archive(self):
        """Reject a ZIP archive even if it has a PGN extension."""
        raw = self.tmp / "archive.pgn"
        with zipfile.ZipFile(raw, "w") as archive:
            archive.writestr("games.pgn", pgn_game("a", "b", 1500, 1500, 0, 0))
        with self.assertRaisesRegex(DataFileError, "ZIP archive"):
            preprocess(raw, self.tmp / "out.csv")

    def test_empty_file(self):
        """Reject an empty raw file."""
        raw = self.write("empty.pgn", "")
        with self.assertRaisesRegex(DataFileError, "empty"):
            preprocess(raw, self.tmp / "out.csv")

    def test_invalid_headers(self):
        """Do not count malformed bracket lines as games."""
        raw = self.write("invalid.pgn", "[not a tag]\n\ntext\n[broken]\n")
        with self.assertRaisesRegex(DataFileError, "No PGN games found"):
            preprocess(raw, self.tmp / "out.csv")

    def test_unreadable_file(self):
        """Report a file permission error using DataFileError."""
        raw = self.write("raw.pgn", "text")
        with patch("chess_analytics.pgn_reader.open", side_effect=PermissionError("Access denied")):
            with self.assertRaisesRegex(DataFileError, "Cannot open"):
                with open_pgn(raw):
                    self.fail("An unreadable file must not be opened")

    def test_negative_time_control(self):
        """Reject negative initial times and increments."""
        for value in ("-20+2", "300+-1"):
            with self.subTest(value=value), self.assertRaises(ValueError):
                classify_time_control(value)

    def test_skip_invalid_games(self):
        """Keep valid games and skip games with invalid metadata."""
        valid = pgn_game("a", "b", 1500, 1500, 0, 0)
        negative = pgn_game("c", "d", 1500, 1500, 0, 0, time_control="-20+2")
        blank = pgn_game("   ", "e", 1500, 1500, 0, 0)
        raw = self.write("mixed.pgn", valid + negative + blank)
        stats = preprocess(raw, self.tmp / "out.csv")

        self.assertEqual(stats.games_read, 3)
        self.assertEqual(stats.games_kept, 1)
        self.assertEqual(stats.skipped["non-standard TimeControl"], 1)
        self.assertEqual(stats.skipped["missing player name"], 1)

    def test_all_games_excluded(self):
        """Allow a valid PGN containing only unsupported game durations."""
        raw = self.write("classical.pgn", pgn_game("a", "b", 1500, 1500, 0, 0,
                                                 time_control="3600+0"))
        stats = preprocess(raw, self.tmp / "out.csv")
        self.assertEqual((stats.games_read, stats.games_kept), (1, 0))

    def test_invalid_compressed_file_cli(self):
        """Report invalid Zstandard data without a traceback."""
        try:
            from compression import zstd
        except ImportError:
            try:
                import zstandard
            except ImportError:
                self.skipTest("Zstandard support is not installed")
        raw = self.tmp / "bad.pgn.zst"
        raw.write_bytes(b"\x28\xb5\x2f\xfd" + b"garbage" * 10)
        errors = io.StringIO()
        with contextlib.redirect_stderr(errors):
            code = cli.main([f"--raw-data={raw}", f"--outfile={self.tmp / 'out.csv'}"])
        self.assertEqual(code, cli.EXIT_ERROR)
        self.assertIn("error:", errors.getvalue())
        self.assertNotIn("Traceback", errors.getvalue())


if __name__ == "__main__":
    unittest.main()
