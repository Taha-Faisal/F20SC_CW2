"""Unit tests for preprocessing (2.1), most improved players (2.3) and the CLI.

Run from the project root with:  python -m unittest discover tests
"""

import contextlib
import io
import tempfile
import unittest
from pathlib import Path

from chess_analytics import cli
from chess_analytics.dataset import list_players, load_games, resolve_player_name
from chess_analytics.errors import DataFileError, InvalidValueError
from chess_analytics.improvement import most_improved
from chess_analytics.pgn_reader import iter_game_headers
from chess_analytics.preprocessing import (
    SkipGame, classify_time_control, game_record_from_headers, main_opening_name, preprocess,
)


def pgn_game(white, black, white_elo, black_elo, white_diff, black_diff,
             date="2024.01.01", time="10:00:00", time_control="180+0",
             opening="Sicilian Defense: Najdorf Variation"):
    """Return the PGN text of one game with the given headers."""
    return (
        f'[Event "Rated game"]\n[White "{white}"]\n[Black "{black}"]\n'
        f'[UTCDate "{date}"]\n[UTCTime "{time}"]\n'
        f'[WhiteElo "{white_elo}"]\n[BlackElo "{black_elo}"]\n'
        f'[WhiteRatingDiff "{white_diff:+d}"]\n[BlackRatingDiff "{black_diff:+d}"]\n'
        f'[Opening "{opening}"]\n[TimeControl "{time_control}"]\n\n1. e4 c5 1-0\n\n'
    )


class TempDirTestCase(unittest.TestCase):
    """Provides ``self.tmp`` (a Path) and a helper to write files into it."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name)

    def tearDown(self):
        self._tmp.cleanup()

    def write(self, name, text):
        path = self.tmp / name
        path.write_text(text, encoding="utf-8")
        return path


class TimeControlTests(unittest.TestCase):
    def test_boundaries(self):
        self.assertIsNone(classify_time_control("15+0"))
        self.assertEqual(classify_time_control("30+0"), "bullet")
        self.assertEqual(classify_time_control("179+0"), "bullet")
        self.assertEqual(classify_time_control("180+0"), "blitz")
        self.assertEqual(classify_time_control("120+3"), "blitz")  # 120 + 40*3 = 240
        self.assertEqual(classify_time_control("480+0"), "rapid")
        self.assertEqual(classify_time_control("1499+0"), "rapid")
        self.assertIsNone(classify_time_control("1500+0"))

    def test_malformed(self):
        for value in ("-", "", "abc", "60"):
            with self.assertRaises(ValueError):
                classify_time_control(value)


class OpeningNameTests(unittest.TestCase):
    def test_variation_removed(self):
        self.assertEqual(main_opening_name("Englund Gambit: Stockholm Variation"), "Englund Gambit")
        self.assertEqual(main_opening_name("Sicilian Defense"), "Sicilian Defense")

    def test_unknown(self):
        self.assertEqual(main_opening_name("?"), "Unknown")
        self.assertEqual(main_opening_name(None), "Unknown")


class GameRecordTests(unittest.TestCase):
    HEADERS = {
        "White": "a", "Black": "b", "WhiteElo": "1500", "BlackElo": "1601",
        "WhiteRatingDiff": "+6", "BlackRatingDiff": "-6", "UTCDate": "2024.03.05",
        "UTCTime": "07:08:09", "TimeControl": "300+0", "Opening": "French Defense: Advance",
    }

    def test_derived_fields(self):
        record = game_record_from_headers(self.HEADERS)
        self.assertEqual(record.time_control, "blitz")
        self.assertEqual((record.white_post_elo, record.black_post_elo), (1506, 1595))
        self.assertEqual(record.game_rating, 1550.5)
        self.assertEqual(record.opening, "French Defense")
        self.assertEqual(record.to_row()[0], "2024-03-05 07:08:09")

    def test_missing_rating_diff_means_no_change(self):
        headers = {k: v for k, v in self.HEADERS.items() if "Diff" not in k}
        record = game_record_from_headers(headers)
        self.assertEqual(record.white_post_elo, 1500)

    def test_skips(self):
        cases = {"WhiteElo": "?", "TimeControl": "-", "UTCDate": "not a date"}
        for key, value in cases.items():
            with self.subTest(key=key), self.assertRaises(SkipGame):
                game_record_from_headers({**self.HEADERS, key: value})


class PgnReaderTests(unittest.TestCase):
    def test_games_split_and_escapes(self):
        text = pgn_game('Quote\\"Man', "b", 1, 2, 0, 0) + pgn_game("c", "d", 1, 2, 0, 0)
        games = list(iter_game_headers(io.BytesIO(text.encode())))
        self.assertEqual(len(games), 2)
        self.assertEqual(games[0]["White"], 'Quote"Man')
        self.assertEqual(games[1]["White"], "c")

    def test_wanted_tags_only(self):
        text = pgn_game("a", "b", 1, 2, 0, 0) + pgn_game("c", "d", 1, 2, 0, 0)
        games = list(iter_game_headers(io.BytesIO(text.encode()), ["White"]))
        self.assertEqual(games, [{"White": "a"}, {"White": "c"}])
        games = list(iter_game_headers(io.BytesIO(text.encode()), ["NoSuchTag"]))
        self.assertEqual(games, [{}, {}])


class PreprocessTests(TempDirTestCase):
    def test_plain_and_zstd_give_same_output(self):
        text = pgn_game("a", "b", 1500, 1500, 5, -5) + pgn_game("a", "b", 1500, 1500, 0, 0,
                                                                time_control="3600+0")
        plain = self.write("raw.pgn", text)
        stats = preprocess(plain, self.tmp / "out1.csv")
        self.assertEqual((stats.games_read, stats.games_kept), (2, 1))

        try:
            import zstandard
        except ImportError:
            self.skipTest("zstandard not installed")
        compressed = self.tmp / "raw.pgn.zst"
        compressed.write_bytes(zstandard.ZstdCompressor().compress(text.encode()))
        preprocess(compressed, self.tmp / "out2.csv")
        self.assertEqual((self.tmp / "out1.csv").read_text(), (self.tmp / "out2.csv").read_text())

    def test_gzip_output_loads(self):
        raw = self.write("raw.pgn", pgn_game("NA", "b", 1500, 1500, 5, -5))
        preprocess(raw, self.tmp / "out.csv.gz")
        games = load_games(self.tmp / "out.csv.gz")
        self.assertEqual(list_players(games), ["b", "NA"])

    def test_errors(self):
        with self.assertRaises(DataFileError):
            preprocess(self.tmp / "missing.pgn", self.tmp / "out.csv")
        not_pgn = self.write("notes.txt", "hello\nworld\n")
        with self.assertRaises(DataFileError):
            preprocess(not_pgn, self.tmp / "out.csv")
        bad_zstd = self.tmp / "bad.zst"
        bad_zstd.write_bytes(b"\x28\xb5\x2f\xfd" + b"garbage" * 10)
        with self.assertRaises(DataFileError):
            preprocess(bad_zstd, self.tmp / "out.csv")
        raw = self.write("raw.pgn", pgn_game("a", "b", 1, 1, 0, 0))
        blocker = self.write("blocker", "a file, not a folder")
        with self.assertRaises(DataFileError):
            preprocess(raw, blocker / "out.csv")
        # A missing output folder is created rather than treated as an error.
        preprocess(raw, self.tmp / "new_dir" / "out.csv")
        self.assertTrue((self.tmp / "new_dir" / "out.csv").exists())


class LoaderTests(TempDirTestCase):
    def test_rejects_bad_files(self):
        bad_files = {
            "raw.csv": "a,b\n1,2\n",
            "empty.csv": "",
            "badvalue.csv": "timestamp,time_control,white,black,white_elo,black_elo,"
                            "white_post_elo,black_post_elo,game_rating,opening\n"
                            "2024-01-01 00:00:00,blitz,a,b,x,1,1,1,1,O\n",
            "badtc.csv": "timestamp,time_control,white,black,white_elo,black_elo,"
                         "white_post_elo,black_post_elo,game_rating,opening\n"
                         "2024-01-01 00:00:00,classical,a,b,1,1,1,1,1,O\n",
        }
        for name, text in bad_files.items():
            with self.subTest(file=name), self.assertRaises(DataFileError):
                load_games(self.write(name, text))
        with self.assertRaises(DataFileError):
            load_games(self.tmp / "missing.csv")


class MostImprovedTests(TempDirTestCase):
    def load(self, text):
        raw = self.write("raw.pgn", text)
        preprocess(raw, self.tmp / "out.csv")
        return load_games(self.tmp / "out.csv")

    def test_first_pre_and_last_post_rating(self):
        games = self.load(
            # alice: first game pre 1500, last game post 1530 -> +30 over 3 games
            pgn_game("alice", "bob", 1500, 1600, 10, -10, time="10:00:00")
            + pgn_game("bob", "alice", 1590, 1510, -10, 10, time="11:00:00")
            + pgn_game("alice", "carol", 1520, 1400, 10, -10, time="12:00:00")
            # a rapid game must not count towards blitz
            + pgn_game("carol", "alice", 1000, 2000, 50, -50, time_control="600+0")
        )
        table = most_improved(games, "blitz")
        self.assertEqual(list(table["player"]), ["alice", "carol", "bob"])
        alice = table.iloc[0]
        self.assertEqual((alice.initial_rating, alice.final_rating,
                          alice.improvement, alice.games_played), (1500, 1530, 30, 3))

    def test_chronological_not_file_order(self):
        games = self.load(
            pgn_game("alice", "bob", 1600, 1500, 5, -5, date="2024.01.02")
            + pgn_game("alice", "bob", 1400, 1500, 5, -5, date="2024.01.01")
        )
        alice = most_improved(games, "blitz").set_index("player").loc["alice"]
        self.assertEqual((alice.initial_rating, alice.final_rating), (1400, 1605))

    def test_limit_and_errors(self):
        games = self.load("".join(pgn_game(f"p{i}", f"q{i}", 1500, 1500, i, -i) for i in range(8)))
        self.assertEqual(len(most_improved(games, "blitz")), 10)
        self.assertEqual(most_improved(games, "blitz").iloc[0].player, "p7")
        with self.assertRaises(InvalidValueError):
            most_improved(games, "classical")
        with self.assertRaises(InvalidValueError):
            most_improved(games, "rapid")  # no rapid games

    def test_resolve_player_name(self):
        games = self.load(pgn_game("Alice", "bob", 1500, 1500, 0, 0))
        self.assertEqual(resolve_player_name(games, "alice"), "Alice")
        with self.assertRaisesRegex(InvalidValueError, "Did you mean"):
            resolve_player_name(games, "Alicee")


class CliTests(TempDirTestCase):
    def run_cli(self, *argv):
        """Run the CLI and return (exit code, stdout, stderr)."""
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = cli.main(list(argv))
        return code, out.getvalue(), err.getvalue()

    def test_end_to_end(self):
        raw = self.write("raw.pgn", pgn_game("alice", "bob", 1500, 1500, 8, -8))
        out = self.tmp / "out.csv"
        code, stdout, _ = self.run_cli(f"--raw-data={raw}", f"--outfile={out}")
        self.assertEqual(code, cli.EXIT_OK)
        self.assertIn("Games kept:    1", stdout)
        code, stdout, _ = self.run_cli(f"--datafile={out}", "--top10", "--time-control=BLITZ")
        self.assertEqual(code, cli.EXIT_OK)
        self.assertIn("alice", stdout)

    def test_usage_errors(self):
        cases = [
            ("--bogus",),
            ("--raw-data=x",),
            ("--datafile=x",),
            ("--datafile=x", "--top10"),
            ("--datafile=x", "--top10", "--time-control=classical"),
            ("--top", "--datafile=x", "--time-control=blitz"),
            ("--raw-data=x", "--outfile=y", "--datafile=z", "--top10"),
        ]
        for argv in cases:
            with self.subTest(argv=argv):
                code, _, stderr = self.run_cli(*argv)
                self.assertEqual(code, cli.EXIT_USAGE)
                self.assertIn("error:", stderr)

    def test_runtime_errors(self):
        code, _, stderr = self.run_cli("--datafile=/no/such/file.csv", "--top10",
                                       "--time-control=blitz")
        self.assertEqual(code, cli.EXIT_ERROR)
        self.assertIn("not found", stderr)
        self.assertNotIn("Traceback", stderr)


if __name__ == "__main__":
    unittest.main()
