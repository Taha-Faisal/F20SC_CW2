"""Unit tests for opening popularity (requirement 2.2).

Run from the project root with:  python -m unittest discover tests
"""

import contextlib
import io
import unittest

import matplotlib

matplotlib.use("Agg")  # draw charts off screen: no window opens during tests

import matplotlib.pyplot as plt  # noqa: E402  (must come after matplotlib.use)
import pandas as pd  # noqa: E402

from chess_analytics import cli  # noqa: E402
from chess_analytics.errors import InvalidValueError  # noqa: E402
from chess_analytics.openings import (  # noqa: E402
    GameFilter,
    draw_popularity,
    opening_popularity,
)
from chess_analytics.preprocessing import preprocess  # noqa: E402

from test_cw2 import TempDirTestCase, pgn_game  # noqa: E402


def make_games(rows):
    """Build a games DataFrame from (time_control, game_rating, opening) tuples."""
    return pd.DataFrame(rows, columns=["time_control", "game_rating", "opening"]).astype(
        {"time_control": "category", "opening": "category"}
    )


class GameFilterTests(unittest.TestCase):
    def test_invalid_values(self):
        with self.assertRaises(InvalidValueError):
            GameFilter(time_control="classical")
        with self.assertRaises(InvalidValueError):
            GameFilter(min_rating=2000, max_rating=1000)

    def test_describe(self):
        self.assertEqual(GameFilter().describe(), "all time controls, all ratings")
        self.assertEqual(GameFilter("blitz", 1500, 2000).describe(), "blitz, rating 1500–2000")
        self.assertEqual(GameFilter(min_rating=1500).describe(), "all time controls, rating ≥ 1500")
        self.assertEqual(GameFilter("rapid", None, 1200).describe(), "rapid, rating ≤ 1200")


class OpeningPopularityTests(unittest.TestCase):
    def setUp(self):
        self.games = make_games(
            [("blitz", 1500.0, "Sicilian Defense")] * 6
            + [("blitz", 1800.5, "French Defense")] * 3
            + [("bullet", 1200.0, "Sicilian Defense")] * 2
            + [("rapid", 2000.0, "Unknown")] * 1
        )

    def test_all_games_percentages(self):
        shares, total = opening_popularity(self.games)
        self.assertEqual(list(shares.index), ["Sicilian Defense", "French Defense"])
        # Unknown is excluded from the bars but still counts in the 12-game total.
        self.assertEqual(total, 12)
        self.assertAlmostEqual(shares.iloc[0], 8 / 12 * 100)

    def test_time_control_filter(self):
        shares, total = opening_popularity(self.games, GameFilter("bullet"))
        self.assertEqual(total, 2)
        self.assertEqual(list(shares.index), ["Sicilian Defense"])
        self.assertAlmostEqual(shares.iloc[0], 100.0)

    def test_rating_bounds_are_inclusive(self):
        _, total = opening_popularity(self.games, GameFilter(min_rating=1500, max_rating=1500))
        self.assertEqual(total, 6)
        # 1800.5 is above an integer max of 1800 and below a min of 1801.
        for game_filter, expected in [(GameFilter(max_rating=1800), False),
                                      (GameFilter(min_rating=1801), False),
                                      (GameFilter(min_rating=1800), True)]:
            with self.subTest(game_filter=game_filter):
                shares, _ = opening_popularity(self.games, game_filter)
                self.assertEqual("French Defense" in shares.index, expected)

    def test_one_percent_threshold(self):
        # 1 game of 100 is exactly 1% (kept); 1 game of 101 is below 1% (dropped).
        rows = [("blitz", 1500.0, "Main Line")] * 99 + [("blitz", 1500.0, "Rare Opening")]
        self.assertIn("Rare Opening", opening_popularity(make_games(rows))[0].index)
        rows.append(("blitz", 1500.0, "Main Line"))
        self.assertNotIn("Rare Opening", opening_popularity(make_games(rows))[0].index)

    def test_empty_selection(self):
        shares, total = opening_popularity(self.games, GameFilter(min_rating=3000))
        self.assertEqual(total, 0)
        self.assertTrue(shares.empty)

    def test_chart(self):
        shares, total = opening_popularity(self.games)
        figure, ax = plt.subplots()
        draw_popularity(ax, shares, GameFilter(), total)
        self.assertEqual(len(ax.patches), 2)  # one bar per opening
        self.assertEqual([t.get_text() for t in ax.get_xticklabels()],
                         ["Sicilian Defense", "French Defense"])
        self.assertIn("%", ax.get_ylabel())
        plt.close(figure)


class OpeningCliTests(TempDirTestCase):
    def run_cli(self, *argv):
        """Run the CLI and return (exit code, stdout, stderr)."""
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = cli.main(list(argv))
        return code, out.getvalue(), err.getvalue()

    def setUp(self):
        super().setUp()
        raw = self.write("raw.pgn", "".join([
            pgn_game("a", "b", 1500, 1500, 5, -5, opening="Sicilian Defense: Najdorf Variation"),
            pgn_game("c", "d", 1600, 1700, 5, -5, opening="French Defense"),
            pgn_game("e", "f", 1000, 1000, 5, -5, time_control="60+0", opening="Sicilian Defense"),
        ]))
        self.datafile = self.tmp / "games.csv"
        preprocess(raw, self.datafile)

    def test_end_to_end(self):
        code, stdout, _ = self.run_cli(f"--datafile={self.datafile}", "--popular-openings")
        self.assertEqual(code, cli.EXIT_OK)
        self.assertIn("3 games analysed (all time controls, all ratings)", stdout)
        self.assertIn("Sicilian Defense", stdout)
        self.assertIn("66.67%", stdout)

        code, stdout, _ = self.run_cli(f"--datafile={self.datafile}", "--popular-openings",
                                       "--time-control=BLITZ", "--min-rating=1600",
                                       "--max-rating", "1700")
        self.assertEqual(code, cli.EXIT_OK)
        self.assertIn("French Defense", stdout)
        self.assertNotIn("Sicilian", stdout)

        code, stdout, _ = self.run_cli(f"--datafile={self.datafile}", "--popular-openings",
                                       "--min-rating=3000")
        self.assertEqual(code, cli.EXIT_OK)
        self.assertIn("No games match", stdout)

    def test_usage_errors(self):
        cases = [
            ("--popular-openings", f"--datafile={self.datafile}", "--min-rating=abc"),
            ("--popular-openings", f"--datafile={self.datafile}", "--time-control=classical"),
            (f"--datafile={self.datafile}", "--top10", "--time-control=blitz", "--min-rating=1000"),
            (f"--datafile={self.datafile}", "--popular-openings", "--top10"),
            ("--popular-openings",),
        ]
        for argv in cases:
            with self.subTest(argv=argv):
                code, _, stderr = self.run_cli(*argv)
                self.assertEqual(code, cli.EXIT_USAGE)
                self.assertIn("error:", stderr)

    def test_min_above_max_is_reported(self):
        code, _, stderr = self.run_cli(f"--datafile={self.datafile}", "--popular-openings",
                                       "--min-rating=2000", "--max-rating=1000")
        self.assertEqual(code, cli.EXIT_ERROR)
        self.assertIn("greater than maximum rating", stderr)
        self.assertNotIn("Traceback", stderr)


if __name__ == "__main__":
    unittest.main()
