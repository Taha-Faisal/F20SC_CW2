"""Unit tests for player similarity analysis (requirement 2.4).

Run from the project root with:
    python -m unittest discover -s tests -v
"""

import contextlib
import io
import unittest

import pandas as pd

from chess_analytics import cli
from chess_analytics.dataset import load_games
from chess_analytics.errors import InvalidValueError
from chess_analytics.preprocessing import preprocess
from chess_analytics.similarity import (
    time_format_percentages,
    time_format_distances,
    black_opening_preferences,
    black_opening_distances,
    most_similar,
    METRICS,
    SimilarityMetric,
)

from test_cw2 import TempDirTestCase, pgn_game


class TimeFormatTests(unittest.TestCase):
    """Test similarity based on time format preferences."""

    def setUp(self):
        """Create individual player records for testing."""
        self.rows = pd.DataFrame({
            "player": [
                "Alice", "Alice", "Bob",
                "Charlie", "Charlie", "David"
            ],
            "time_control": [
                "bullet", "blitz", "bullet",
                "bullet", "blitz", "rapid"
            ],
        })

    def test_percentages(self):
        """Check that game counts become correct percentages."""
        percentages = time_format_percentages(self.rows)

        self.assertAlmostEqual(
            percentages.loc["Alice", "bullet"], 50.0
        )
        self.assertAlmostEqual(
            percentages.loc["Alice", "blitz"], 50.0
        )
        self.assertAlmostEqual(
            percentages.loc["Alice", "rapid"], 0.0
        )

    def test_missing_time_formats(self):
        """Check that missing time formats are included as zero."""
        rows = self.rows[self.rows["player"] == "Bob"]
        percentages = time_format_percentages(rows)

        self.assertEqual(
            list(percentages.columns),
            ["bullet", "blitz", "rapid"]
        )
        self.assertEqual(
            list(percentages.loc["Bob"]),
            [100.0, 0.0, 0.0]
        )

    def test_euclidean_distance(self):
        """Check distances against manually calculated values."""
        distances = time_format_distances(self.rows, "Alice")

        self.assertAlmostEqual(
            distances.loc["Bob"], 70.710678, places=5
        )
        self.assertAlmostEqual(
            distances.loc["David"], 122.474487, places=5
        )

    def test_identical_preferences(self):
        """Identical time format preferences have zero distance."""
        distances = time_format_distances(self.rows, "Alice")

        self.assertAlmostEqual(distances.loc["Charlie"], 0.0)

    def test_unknown_time_format_player(self):
        """Report a clear error when the target has no time format data."""
        with self.assertRaisesRegex(InvalidValueError, "no time format data"):
            time_format_distances(self.rows, "UnknownPlayer")


class BlackOpeningTests(unittest.TestCase):
    """Test similarity based on favourite black openings."""

    def setUp(self):
        """Create player records containing white and black games."""
        self.rows = pd.DataFrame({
            "player": [
                "Alice", "Alice", "Alice", "Bob",
                "Bob", "Charlie", "David"
            ],
            "colour": [
                "black", "black", "black", "black",
                "white", "black", "white"
            ],
            "opening": [
                "Sicilian", "Sicilian", "French",
                "Sicilian", "French", "French", "French"
            ],
        })

    def test_favourite_opening(self):
        """Check that the most frequently played opening is selected."""
        preferences = black_opening_preferences(self.rows)

        self.assertEqual(
            preferences.loc["Alice", "opening"], "Sicilian"
        )
        self.assertAlmostEqual(
            preferences.loc["Alice", "percentage"],
            200 / 3
        )

    def test_white_games_ignored(self):
        """Check that games played as white are not counted."""
        preferences = black_opening_preferences(self.rows)

        self.assertAlmostEqual(
            preferences.loc["Bob", "percentage"], 100.0
        )
        self.assertNotIn("David", preferences.index)

    def test_matching_openings(self):
        """Exclude players with different favourite openings."""
        distances = black_opening_distances(self.rows, "Alice")

        self.assertIn("Bob", distances.index)
        self.assertNotIn("Charlie", distances.index)

    def test_absolute_distance(self):
        """Check the absolute difference between percentages."""
        distances = black_opening_distances(self.rows, "Alice")

        self.assertAlmostEqual(
            distances.loc["Bob"], 100 / 3
        )

    def test_no_black_games(self):
        """Report an error if the selected player has no black games."""
        with self.assertRaises(InvalidValueError):
            black_opening_distances(self.rows, "David")

    def test_tied_openings(self):
        """Resolve equally popular openings alphabetically."""
        rows = pd.DataFrame({
            "player": ["Alice", "Alice"],
            "colour": ["black", "black"],
            "opening": ["Sicilian", "French"],
        })

        preferences = black_opening_preferences(rows)

        self.assertEqual(
            preferences.loc["Alice", "opening"], "French"
        )


class SimilarityRankingTests(TempDirTestCase):
    """Test the reusable ranking function with preprocessed data."""

    def setUp(self):
        """Create a dataset containing more than ten other players."""
        super().setUp()

        text = "".join(
            pgn_game(
                "Alice", f"player{i:02d}",
                1500, 1500, 0, 0
            )
            for i in range(12)
        )

        raw = self.write("raw.pgn", text)
        self.datafile = self.tmp / "out.csv"

        preprocess(raw, self.datafile)
        self.games = load_games(self.datafile)

    def test_top_ten(self):
        """Check that no more than ten players are returned."""
        results = most_similar(
            self.games, "Alice", time_format_distances
        )

        self.assertEqual(len(results), 10)
        self.assertEqual(list(results.index), list(range(1, 11)))

    def test_selected_player_excluded(self):
        """Check that a player is not compared with themselves."""
        results = most_similar(
            self.games, "Alice", time_format_distances
        )

        self.assertNotIn("Alice", results["player"].tolist())

    def test_modular_metric(self):
        """Check that a new metric works without changing the sorter."""
        def custom_metric(rows, target):
            """Return artificial distances for testing."""
            return pd.Series({
                target: 0.0,
                "player00": 30.0,
                "player01": 10.0,
                "player02": 20.0,
            })

        results = most_similar(
            self.games, "Alice", custom_metric
        )

        self.assertEqual(
            results["player"].tolist(),
            ["player01", "player02", "player00"]
        )

    def test_fewer_than_ten(self):
        """Return only available eligible players."""
        games = self.games.head(2)

        results = most_similar(
            games, "Alice", time_format_distances
        )

        self.assertEqual(len(results), 2)

    def test_unknown_player(self):
        """Report an error for a player not in the dataset."""
        with self.assertRaises(InvalidValueError):
            most_similar(
                self.games, "UnknownPlayer",
                time_format_distances
            )

    def test_case_insensitive_name(self):
        """Reuse the existing case-insensitive player-name lookup."""
        results = most_similar(
            self.games, "alice", time_format_distances
        )

        self.assertEqual(len(results), 10)
        self.assertNotIn("Alice", results["player"].tolist())

    def test_ties_ordered_by_games_played(self):
        """Among equal distances, players with more games rank first."""
        games = self.games
        extra = self.write("extra.pgn", "".join(
            pgn_game("player11", "player10", 1500, 1500, 0, 0)
            for _ in range(3)
        ) + pgn_game("Alice", "player05", 1500, 1500, 0, 0))
        preprocess(extra, self.tmp / "extra.csv")
        games = pd.concat(
            [games, load_games(self.tmp / "extra.csv")], ignore_index=True
        )

        results = most_similar(games, "Alice", time_format_distances)

        # Everyone plays only blitz, so every distance is 0.00.
        self.assertTrue((results["distance"] == 0).all())
        self.assertEqual(
            results["player"].tolist()[:3],
            ["player10", "player11", "player05"]
        )
        self.assertEqual(
            results["games_played"].tolist()[:3], [4, 4, 2]
        )

    def test_invalid_limit(self):
        """Reject ranking limits that are not positive integers."""
        for limit in (0, -1, 2.5, "10", True):
            with self.subTest(limit=limit):
                with self.assertRaisesRegex(InvalidValueError, "positive integer"):
                    most_similar(self.games, "Alice", time_format_distances, limit)

    def test_custom_limit(self):
        """Allow a valid ranking limit smaller than ten."""
        results = most_similar(self.games, "Alice", time_format_distances, limit=3)
        self.assertEqual(len(results), 3)

    def test_missing_columns(self):
        """Report missing required columns before calculating similarity."""
        games = self.games.drop(columns=["opening"])
        with self.assertRaisesRegex(InvalidValueError, "Missing game columns: opening"):
            most_similar(games, "Alice", time_format_distances)

    def test_empty_dataset(self):
        """Report an empty dataset with a clear error message."""
        with self.assertRaisesRegex(InvalidValueError, "dataset contains no games"):
            most_similar(self.games.head(0), "Alice", time_format_distances)



class SimilarityCliTests(TempDirTestCase):
    """Test both required player similarity commands."""

    def setUp(self):
        """Create preprocessed games for CLI testing."""
        super().setUp()

        text = (
            pgn_game("Bob", "Alice", 1500, 1500, 0, 0)
            + pgn_game("Alice", "Bob", 1500, 1500, 0, 0)
        )

        raw = self.write("raw.pgn", text)
        self.datafile = self.tmp / "out.csv"

        preprocess(raw, self.datafile)

    def run_cli(self, *argv):
        """Run the CLI and capture its output and exit code."""
        out = io.StringIO()
        err = io.StringIO()

        with contextlib.redirect_stdout(out):
            with contextlib.redirect_stderr(err):
                code = cli.main(list(argv))

        return code, out.getvalue(), err.getvalue()

    def test_time_formats_cli(self):
        """Check the time format similarity command."""
        code, stdout, stderr = self.run_cli(
            f"--datafile={self.datafile}",
            "--players-similar-to=Alice",
            "--time-formats"
        )

        self.assertEqual(code, cli.EXIT_OK)
        self.assertIn("Bob", stdout)
        self.assertIn("0.00", stdout)
        self.assertEqual(stderr, "")

    def test_black_openings_cli(self):
        """Check the black opening similarity command."""
        code, stdout, stderr = self.run_cli(
            f"--datafile={self.datafile}",
            "--players-similar-to=Alice",
            "--black-openings"
        )

        self.assertEqual(code, cli.EXIT_OK)
        self.assertIn("Bob", stdout)
        self.assertIn("0.00", stdout)
        self.assertEqual(stderr, "")

    def test_missing_metric(self):
        """Require one similarity metric to be selected."""
        code, _, _ = self.run_cli(
            f"--datafile={self.datafile}",
            "--players-similar-to=Alice"
        )

        self.assertEqual(code, cli.EXIT_USAGE)

    def test_multiple_metrics(self):
        """Prevent two similarity metrics being selected together."""
        code, _, _ = self.run_cli(
            f"--datafile={self.datafile}",
            "--players-similar-to=Alice",
            "--time-formats",
            "--black-openings"
        )

        self.assertEqual(code, cli.EXIT_USAGE)

    def test_heading_uses_stored_name(self):
        """The CLI shows the player's name as stored, not as typed."""
        code, stdout, _ = self.run_cli(
            f"--datafile={self.datafile}",
            "--players-similar-to=ALICE",
            "--time-formats"
        )

        self.assertEqual(code, cli.EXIT_OK)
        self.assertIn("similar to Alice", stdout)
        self.assertNotIn("ALICE", stdout)

    def test_unknown_player_cli(self):
        """Report an unknown player without displaying a traceback."""
        code, _, stderr = self.run_cli(
            f"--datafile={self.datafile}",
            "--players-similar-to=UnknownPlayer",
            "--time-formats"
        )

        self.assertEqual(code, cli.EXIT_ERROR)
        self.assertIn("does not appear in the data", stderr)
        self.assertNotIn("Traceback", stderr)


class MetricRegistryTests(unittest.TestCase):
    """The CLI and GUI both take their metric choices from METRICS."""

    def test_every_metric_has_a_cli_flag(self):
        """Each registered metric becomes a --<key> flag."""
        parser = cli.build_parser()
        for key in METRICS:
            args = parser.parse_args(
                ["--datafile=x", "--players-similar-to=A", f"--{key}"]
            )
            self.assertEqual(args.similarity_metric, key)

    def test_new_metric_needs_no_other_change(self):
        """A metric added to METRICS is offered by the CLI automatically."""
        def same_distance(rows, target):
            """Every player is equally similar."""
            return pd.Series(0.0, index=rows["player"].unique())

        extra = SimilarityMetric(
            key="test-metric", label="Test", help="test",
            explanation="test", distances=same_distance,
        )
        METRICS[extra.key] = extra
        try:
            args = cli.build_parser().parse_args(
                ["--datafile=x", "--players-similar-to=A", "--test-metric"]
            )
            self.assertEqual(args.similarity_metric, "test-metric")
        finally:
            del METRICS[extra.key]


if __name__ == "__main__":
    unittest.main()
