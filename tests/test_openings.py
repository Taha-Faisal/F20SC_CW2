"""Unit tests for GameFilter/select_games and opening popularity (2.2).

Run from the project root with:  python -m unittest discover tests
"""

import contextlib
import io
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import pandas as pd

from chess_analytics import cli
from chess_analytics.dataset import COLUMNS, GameFilter, load_games, select_games
from chess_analytics.errors import ChessAppError, InvalidValueError
from chess_analytics.openings import format_popularity_table, opening_popularity


def make_games(rows):
    """Build a games DataFrame from (time_control, game_rating, opening) tuples."""
    return pd.DataFrame({
        "time_control": pd.Categorical([tc for tc, _, _ in rows]),
        "game_rating": [float(rating) for _, rating, _ in rows],
        "opening": pd.Categorical([opening for _, _, opening in rows]),
    })


class GameFilterTests(unittest.TestCase):
    def setUp(self):
        self.games = make_games([
            ("blitz", 1499.5, "A"), ("blitz", 1500, "A"), ("blitz", 1800, "B"),
            ("blitz", 1800.5, "B"), ("rapid", 1600, "C"),
        ])

    def test_bounds_are_inclusive(self):
        selected = select_games(self.games, GameFilter(min_rating=1500, max_rating=1800))
        self.assertEqual(list(selected["game_rating"]), [1500.0, 1800.0, 1600.0])

    def test_none_means_unbounded(self):
        self.assertEqual(len(select_games(self.games, GameFilter())), 5)
        self.assertEqual(len(select_games(self.games, GameFilter(min_rating=1800))), 2)
        self.assertEqual(len(select_games(self.games, GameFilter(max_rating=1500))), 2)

    def test_time_control_is_case_insensitive(self):
        game_filter = GameFilter(time_control="Rapid")
        self.assertEqual(game_filter.time_control, "rapid")
        self.assertEqual(list(select_games(self.games, game_filter)["opening"]), ["C"])

    def test_invalid_values(self):
        with self.assertRaises(InvalidValueError):
            GameFilter(time_control="classical")
        with self.assertRaises(InvalidValueError):
            GameFilter(min_rating=1800, max_rating=1500)
        # still a ValueError, for code that catches the built-in exception
        with self.assertRaises(ValueError):
            GameFilter(min_rating=2, max_rating=1)

    def test_describe(self):
        self.assertEqual(GameFilter().describe(), "all time controls, all ratings")
        self.assertEqual(GameFilter("blitz", 1500, 1800).describe(), "blitz, rating 1500–1800")


class OpeningPopularityTests(unittest.TestCase):
    def test_threshold_at_exactly_one_percent(self):
        # 100 games: A 98, B and C one each (exactly 1%, so kept)
        rows = [("blitz", 1500, "A")] * 98 + [("blitz", 1500, "B"), ("blitz", 1500, "C")]
        games = make_games(rows)
        result = opening_popularity(games, threshold=1.0)
        self.assertEqual(result.games_selected, 100)
        self.assertEqual(list(result.table["opening"]), ["A", "B", "C"])
        self.assertEqual(list(result.table["percentage"]), [98.0, 1.0, 1.0])
        result = opening_popularity(games, threshold=1.5)
        self.assertEqual(list(result.table["opening"]), ["A"])

    def test_percentages_are_of_the_selected_games(self):
        games = make_games([("blitz", 1500, "A"), ("blitz", 1500, "B"),
                            ("rapid", 1500, "A"), ("rapid", 1500, "A")])
        result = opening_popularity(games, GameFilter(time_control="blitz"))
        self.assertEqual(result.games_selected, 2)
        self.assertEqual(dict(zip(result.table["opening"], result.table["percentage"], strict=True)),
                         {"A": 50.0, "B": 50.0})

    def test_ranked_most_popular_first_ties_alphabetical(self):
        games = make_games([("blitz", 1500, o) for o in ["B", "A", "C", "C", "B", "A", "C"]])
        result = opening_popularity(games)
        self.assertEqual(list(result.table["opening"]), ["C", "A", "B"])
        self.assertEqual(list(result.table.index), [1, 2, 3])

    def test_empty_selection_is_not_an_error(self):
        games = make_games([("blitz", 1500, "A")])
        result = opening_popularity(games, GameFilter(min_rating=3000))
        self.assertTrue(result.empty)
        self.assertEqual(result.games_selected, 0)
        self.assertIn("No games match", format_popularity_table(result))


class PopularOpeningsCliTests(unittest.TestCase):
    def setUp(self):
        os.environ.setdefault("MPLBACKEND", "Agg")  # never open a window in tests
        self._tmp = tempfile.TemporaryDirectory()
        path = Path(self._tmp.name) / "games.csv"
        header = ",".join(COLUMNS)
        row = "2024-01-01 10:00:00,{tc},w{i},b{i},{r},{r},{r},{r},{r}.0,{op}"
        lines = [header] + [row.format(tc="blitz", i=i, r=1500, op="Sicilian Defense") for i in range(3)] \
            + [row.format(tc="rapid", i=9, r=2000, op="French Defense")]
        path.write_text("\n".join(lines) + "\n", encoding="utf-8")
        self.datafile = str(path)

    def tearDown(self):
        self._tmp.cleanup()

    def run_cli(self, *argv):
        out, err = io.StringIO(), io.StringIO()
        # MPLBACKEND (setUp) is ignored if another test already imported
        # matplotlib (e.g. test_gui), so also stop plt.show() opening a window.
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err), \
                mock.patch("matplotlib.pyplot.show"):
            code = cli.main(["--datafile", self.datafile, *argv])
        return code, out.getvalue(), err.getvalue()

    def test_table_and_exit_codes(self):
        code, out, _ = self.run_cli("--popular-openings", "--time-control", "blitz")
        self.assertEqual(code, 0)
        self.assertIn("Sicilian Defense", out)
        self.assertNotIn("French Defense", out)
        code, out, _ = self.run_cli("--popular-openings", "--min-rating", "5000")
        self.assertEqual(code, 0)
        self.assertIn("No games match", out)

    def test_usage_errors(self):
        for argv in (["--popular-openings", "--min-rating", "2000", "--max-rating", "1000"],
                     ["--top10", "--time-control", "blitz", "--min-rating", "1000"],
                     ["--popular-openings", "--min-rating", "abc"],
                     ["--popular-openings", "--time-control", "classical"]):
            code, _, err = self.run_cli(*argv)
            self.assertEqual(code, 2, argv)
            self.assertIn("error:", err)
            self.assertNotIn("Traceback", err)

    def test_unknown_counts_in_total_but_is_not_listed(self):
        games = make_games([("blitz", 1500, "Sicilian Defense")] * 3 + [("blitz", 1500, "Unknown")])
        result = opening_popularity(games)
        self.assertEqual(result.games_selected, 4)
        self.assertEqual(list(result.table["opening"]), ["Sicilian Defense"])
        self.assertAlmostEqual(result.table["percentage"].iloc[0], 75.0)

    def test_loaded_file_gives_same_result_as_dataframe(self):
        games = load_games(self.datafile)
        result = opening_popularity(games, GameFilter(max_rating=1600))
        self.assertEqual(list(result.table["opening"]), ["Sicilian Defense"])
        self.assertIsInstance(InvalidValueError("x"), ChessAppError)


if __name__ == "__main__":
    unittest.main()
