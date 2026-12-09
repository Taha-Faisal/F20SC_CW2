"""Tests for the GUI helpers (2.5).

The helpers in gui_support need no display.  The smoke test at the end opens
the real window briefly and is skipped where tkinter or a display is missing.

Run from the project root with:  python -m unittest discover tests
"""

import time
import unittest
from unittest.mock import patch

from chess_analytics.errors import DataFileError, InvalidValueError
from chess_analytics.gui_support import BackgroundTasks, PlayerIndex, is_partial_rating, parse_rating


def run_until_idle(tasks, timeout=5.0):
    """Poll like the GUI's main loop does, until the task has finished."""
    deadline = time.time() + timeout
    while tasks.busy:
        tasks.poll()
        if time.time() > deadline:
            raise AssertionError("background task did not finish")
        time.sleep(0.01)
    tasks.poll()


class BackgroundTasksTests(unittest.TestCase):
    def test_result_progress_and_error_reach_the_callbacks(self):
        tasks, seen = BackgroundTasks(), []

        def work(report):
            report(1)
            report(2)
            return "result"

        tasks.start(work, on_done=lambda r: seen.append(("done", r)),
                    on_error=lambda e: seen.append(("error", e)),
                    on_progress=lambda p: seen.append(("progress", p)))
        self.assertTrue(tasks.busy)
        run_until_idle(tasks)
        self.assertEqual(seen, [("progress", 1), ("progress", 2), ("done", "result")])

        tasks.start(lambda report: 1 / 0, on_done=seen.append,
                    on_error=lambda e: seen.append(type(e).__name__))
        run_until_idle(tasks)
        self.assertEqual(seen[-1], "ZeroDivisionError")

    def test_one_task_at_a_time(self):
        tasks = BackgroundTasks()
        tasks.start(lambda report: time.sleep(0.2), lambda r: None, lambda e: None)
        with self.assertRaises(RuntimeError):
            tasks.start(lambda report: None, lambda r: None, lambda e: None)
        run_until_idle(tasks)
        self.assertFalse(tasks.busy)

    def test_thread_start_failure_allows_retry(self):
        """Check that a failed thread start does not leave the task busy."""
        tasks, seen = BackgroundTasks(), []
        with patch("chess_analytics.gui_support.threading.Thread.start",
                   side_effect=RuntimeError("Cannot start thread")):
            with self.assertRaises(RuntimeError):
                tasks.start(lambda report: None, seen.append, seen.append)
        self.assertFalse(tasks.busy)
        tasks.start(lambda report: "recovered", seen.append, seen.append)
        run_until_idle(tasks)
        self.assertEqual(seen, ["recovered"])

    def test_callbacks_run_only_when_polled(self):
        # the worker must never call back into the GUI from its own thread
        tasks, seen = BackgroundTasks(), []
        tasks.start(lambda report: "x", seen.append, seen.append)
        time.sleep(0.1)
        self.assertEqual(seen, [])
        tasks.poll()
        self.assertEqual(seen, ["x"])


class RatingFieldTests(unittest.TestCase):
    def test_parse(self):
        self.assertIsNone(parse_rating(""))
        self.assertIsNone(parse_rating("   "))
        self.assertEqual(parse_rating(" 1500 "), 1500)
        for bad in ("abc", "-5", "15.5", "99999"):
            with self.assertRaises(InvalidValueError):
                parse_rating(bad)

    def test_non_decimal_digits(self):
        """Reject digit-like characters that cannot be converted to integers."""
        for text in ("²", "①", "15²"):
            with self.subTest(text=text):
                self.assertFalse(is_partial_rating(text))
                with self.assertRaises(InvalidValueError):
                    parse_rating(text)

    def test_keystroke_validation(self):
        self.assertTrue(is_partial_rating(""))
        self.assertTrue(is_partial_rating("1500"))
        self.assertFalse(is_partial_rating("15a"))
        self.assertFalse(is_partial_rating("15000"))


class PlayerIndexTests(unittest.TestCase):
    def setUp(self):
        self.index = PlayerIndex(["alice", "Bob", "bobby", "carol", "Zebob"])

    def test_search_prefix_first_then_contains(self):
        matches, total = self.index.search("BOB")
        self.assertEqual(matches, ["Bob", "bobby", "Zebob"])
        self.assertEqual(total, 3)

    def test_search_limit_and_empty_text(self):
        matches, total = self.index.search("", limit=2)
        self.assertEqual((matches, total), (["alice", "Bob"], 5))
        self.assertEqual(self.index.search("nobody"), ([], 0))

    def test_lookup_only_accepts_real_players(self):
        self.assertEqual(self.index.lookup("ALICE"), "alice")
        self.assertEqual(self.index.lookup("bob"), "Bob")
        self.assertIsNone(self.index.lookup("bo"))
        self.assertIn("CAROL", self.index)
        self.assertEqual(len(self.index), 5)


class GuiSmokeTest(unittest.TestCase):
    def test_window_builds(self):
        try:
            import tkinter
            root = tkinter.Tk()
        except Exception as exc:  # no tkinter or no display (e.g. a server)
            self.skipTest(f"no GUI available: {exc}")
        try:
            root.withdraw()
            from chess_analytics.gui import ChessAnalyticsApp
            app = ChessAnalyticsApp(root)
            root.update()
            self.assertTrue(all("disabled" in button.state() for button in app._analysis_buttons))
        finally:
            root.destroy()

    def _make_app(self):
        """Create a real GUI window, or skip when no display is available."""
        try:
            import tkinter
            root = tkinter.Tk()
        except Exception as exc:
            self.skipTest(f"no GUI available: {exc}")
        root.withdraw()
        from chess_analytics.gui import ChessAnalyticsApp
        app = ChessAnalyticsApp(root)
        root.update()
        return root, app

    def test_destroy_cancels_callbacks(self):
        """Cancel both pending GUI timers even when the root is destroyed directly."""
        root, app = self._make_app()
        try:
            app.player_search_var.set("Alice")
            jobs = (app._poll_job, app._search_job)
            for job in jobs:
                self.assertIsNotNone(job)
                self.assertIn(job, root.tk.call("after", "info"))
        finally:
            root.destroy()
        for job in jobs:
            self.assertNotIn(job, root.tk.call("after", "info"))

    def test_refresh_cancels_pending_search(self):
        """An immediate refresh must not leave an untracked search timer."""
        root, app = self._make_app()
        try:
            app.player_search_var.set("Alice")
            job = app._search_job
            self.assertIsNotNone(job)
            app._update_player_list()
            self.assertIsNone(app._search_job)
            self.assertNotIn(job, root.tk.call("after", "info"))
        finally:
            root.destroy()

    def test_failed_load_preserves_data_and_allows_retry(self):
        """Report a failed load, keep the old data and allow another task."""
        root, app = self._make_app()
        try:
            import pandas as pd
            app.games = pd.DataFrame({"time_control": ["blitz"]})
            app.players = PlayerIndex(["Alice"])
            previous = app.games
            with patch("chess_analytics.gui.load_games",
                       side_effect=DataFileError("Invalid data file")), patch(
                           "chess_analytics.gui.messagebox.showerror") as dialog:
                app._load_data("invalid.csv")
                run_until_idle(app.tasks)
                dialog.assert_called_once_with("Error", "Invalid data file", parent=root)
            self.assertIs(app.games, previous)
            self.assertEqual(app.status_var.get(), "Ready.")
            self.assertTrue(all("disabled" not in button.state()
                                for button in app._analysis_buttons))
            seen = []
            app._start_task("Retrying", lambda report: "success", seen.append)
            run_until_idle(app.tasks)
            self.assertEqual(seen, ["success"])
        finally:
            root.destroy()


if __name__ == "__main__":
    unittest.main()
