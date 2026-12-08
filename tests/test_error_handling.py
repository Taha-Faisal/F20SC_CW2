"""Unit tests for application error handling."""

import contextlib
import io
import unittest

from chess_analytics import cli


class ErrorHandlingTests(unittest.TestCase):
    """Test how the application handles invalid input."""

    def test_preprocessing_with_time_control(self):
        """Check that preprocessing rejects time control arguments."""

        errors = io.StringIO()

        # Run preprocessing with an invalid argument combination.
        with contextlib.redirect_stderr(errors):
            code = cli.main([
                "--raw-data=sample.pgn",
                "--outfile=validation_test.csv",
                "--time-control=blitz"
            ])

        # Check the exit code and error message.
        self.assertEqual(code, cli.EXIT_USAGE)
        self.assertIn(
            "--time-control cannot be used with preprocessing",
            errors.getvalue()
        )


if __name__ == "__main__":
    unittest.main()