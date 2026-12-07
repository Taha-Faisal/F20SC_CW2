"""Tests for the GUI helpers (2.5).

The helpers in gui_support need no display.  The smoke test at the end opens
the real window briefly and is skipped where tkinter or a display is missing.

Run from the project root with:  python -m unittest discover tests
"""

import time
import unittest

from chess_analytics.errors import InvalidValueError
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


if __name__ == "__main__":
    unittest.main()
