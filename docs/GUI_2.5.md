# Design: 2.5 GUI (and merging 2.2)

Owner: Danish. Status: implemented in `chess_analytics/gui.py` and `chess_analytics/gui_support.py`.
2.2 was merged following the plan in [ARCHITECTURE_2.3.md](ARCHITECTURE_2.3.md), section 7.

---

## 1. What 2.5 must do (spec recap)

* Run every task from the GUI: preprocessing (2.1), opening popularity (2.2), most improved (2.3) and player similarity (2.4), including choosing the data files.
* Several tasks in one session.
* Only legal input: time controls are bullet, blitz or rapid, and player names (and openings) must come from the data set.
* Started by `cw2.py` with no arguments.
* Errors are reported in the GUI and the user can carry on (2.6).

## 2. Window layout

```
┌ Chess Analytics — F20SC Coursework 2 ───────────────────────────────────────┐
│ Preprocessed data file: [Open data file…]  /path/games.csv                  │
│   3,081,891 games (1,323,730 bullet, …); 605,985 players.                   │
├ Preprocess (2.1) │ Opening popularity (2.2) │ Most improved (2.3) │ Similar players (2.4) ┤
│  (one tab per task, see below)                                              │
├─────────────────────────────────────────────────────────────────────────────┤
│ status text                                          [busy progress bar]    │
└─────────────────────────────────────────────────────────────────────────────┘
```

| Tab | Input widgets (legal values only) | Output |
|---|---|---|
| Preprocess (2.1) | file dialogs for the raw file and the output file; "open the result when finished" | live "games read / kept" count, then the summary; the result is loaded for analysis |
| Opening popularity (2.2) | read-only drop-down: All / bullet / blitz / rapid; min and max rating spinboxes that only accept digits (empty = no limit) | bar chart embedded in the window, with matplotlib's toolbar for zooming and saving a PNG |
| Most improved (2.3) | read-only drop-down: bullet / blitz / rapid | table: rank, player, initial rating, final rating, improvement, games |
| Similar players (2.4) | search box plus a list of the players **in the loaded data**; radio buttons for the metric | table: rank, player, distance, games played, plus a caption explaining the metric |

The data file is loaded **once** and shared by every analysis tab, so a user can run any number of analyses, and load another file, in one session.

## 3. Design decisions

* **The same functions as the CLI.** Each tab builds its input and calls `opening_popularity`, `most_improved`, `most_similar` or `preprocess`, exactly as `cli.py` does. No analysis logic lives in the GUI, so the CLI and GUI can't disagree. 2.2's `draw_popularity(ax, result)` draws onto an `Axes`, so the GUI embeds the same chart with `FigureCanvasTkAgg`.
* **Slow work runs on a worker thread.** On the 1-day dataset (3.08 M games), loading takes about 6 s and similarity about 5 s, so running them in a button handler would freeze the window. `gui_support.BackgroundTasks` runs one task at a time on a thread. Tk widgets may only be used from the main thread, so the worker puts its result, progress or exception on a `queue.Queue`, and the GUI polls it every 100 ms with `after()`. While a task runs, the buttons are disabled and a progress bar and "busy" cursor show the app is working.
* **Searchable player list instead of a drop-down.** With 606 k players, a combobox is unusable. The list shows the first 500 names that match the search text (prefix matches first), filtered 250 ms after the user stops typing. A player can only be chosen from the list, or by typing a name that exists exactly (any letter case), so a non-existent name can't be submitted.
* **Openings.** None of the four analyses takes an opening as input, so there's no opening field to restrict. If one is added, `dataset.list_openings(games)` gives the legal values for a read-only drop-down.
* **Errors.** Every task's exception is passed back to the GUI thread. `ChessAppError` (bad file, min > max, player with no black games…) is shown in an error dialog with the same message the CLI prints. Anything unexpected is shown as "Unexpected error" and its traceback goes to the console for the developers. `report_callback_exception` does the same for errors in event handlers. After any error the app keeps running with the data it already had.
* **Results are cleared when another file is loaded**, so a table never shows results from a different data set.
* **Closing during a task** asks for confirmation. The worker thread is a daemon, so it doesn't keep the process alive.

## 4. Module responsibilities

| Module | Responsibility |
|---|---|
| `gui.py` | `ChessAnalyticsApp` (layout, event handlers, presenting results) and `main()` |
| `gui_support.py` | no tkinter: `BackgroundTasks`, `parse_rating`/`is_partial_rating`, `PlayerIndex` (case-insensitive search). Unit tested without a display |
| `dataset.py` | `GameFilter`, `select_games` (moved from 2.2 so other analyses can reuse them), `load_games`, `list_players` |
| `openings.py` | 2.2 analysis and chart drawing |

## 5. Merging 2.2 (changes to shared files)

* `errors.py`: `InvalidValueError` is now also a `ValueError` (plan 7.3).
* `dataset.py`: added `GameFilter` and `select_games`. Existing functions are unchanged.
* `openings.py`: new. It's the 2.2 code using the shared loader and errors, and it returns an `OpeningPopularity` result (table, number of games selected, filter).
* `cli.py`: added `--popular-openings`, `--min-rating`, `--max-rating`, `run_popular_openings`, and the checks in `_validate()` (bounds only with `--popular-openings`, min ≤ max → exit code 2).
* Not done yet (optional, plan 7.3): `load_games(columns=...)` and `most_improved` using `select_games`. They're performance-only changes to 2.1/2.3 code, left for their owner.

## 6. Tests

* `tests/test_openings.py`: `GameFilter` bounds (inclusive, unbounded, min > max, case-insensitive time control), the threshold at exactly 1%, percentages of the *selected* games, tie order, an empty selection, and CLI exit codes.
* `tests/test_gui.py`: `BackgroundTasks` (results, progress and errors reach the callbacks only when polled; one task at a time), rating parsing, and player search. A smoke test builds the real window, and is skipped where there is no display.
* Manual walkthrough on the 1-day dataset: preprocess → auto-load → each tab → error cases (no file chosen, min > max, empty selection, no player chosen, bad data file, unexpected exception) → the app is still usable afterwards.
