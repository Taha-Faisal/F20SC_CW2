# Architecture plan: 2.3 Most improved players

Owner: Taha. Status: implemented in `chess_analytics/improvement.py`. This plan documents the design and the planned changes.
Section 7 is based on a review of the teammate's 2.2 code (`Section_2.2_Opening_Popularity.zip`, received 2026-11-29).

---

## 1. What 2.3 must do (spec recap)

* For one time control (bullet, blitz or rapid), find each player's **first** and **last** game in the dataset.
* Improvement = post-game rating of the last game minus the pre-game rating of the first game.
* Show the **10 most improved** players, most improved first, with name, initial rating, final rating and number of games played.
* CLI: `cw2.py --datafile=FILE --top10 --time-control=TC`
* GUI (owned by the 2.5 teammate): the same analysis, with the time control chosen from a fixed list of the three legal values.

## 2. Where 2.3 sits in the application

```
                 cw2.py  (no args → GUI, args → CLI)
                    │
        ┌───────────┴────────────┐
     cli.py                   gui.py (2.5)
        │  ANALYSES registry      │
        ▼                         ▼
 ┌──────────────── analysis layer (pure functions, no I/O) ────────────────┐
 │ openings (2.2)     improvement.py (2.3)     similarity (2.4)            │
 └──────────────────────────────┬──────────────────────────────────────────┘
                                ▼
                 dataset.py: load_games(), player_games(), helpers
                                ▼
                 preprocessed CSV  ◄── preprocessing.py (2.1) ◄── pgn_reader.py ◄── .pgn.zst
```

**Design rule:** analysis modules are **pure**. They take a DataFrame and return a DataFrame, and never print, plot or read files. The CLI and the GUI do all the presentation. This lets the same `most_improved()` serve both front ends, and makes it easy to unit test.

## 3. Data flow for `--top10`

1. `cli.main()` parses the arguments. `_time_control` normalises the value (`"Blitz"` becomes `"blitz"`) or rejects it with a usage error (exit code 2).
2. `_validate()` checks the combination: `--top10` requires `--time-control`, and can't be combined with `--raw-data`.
3. `dataset.load_games(path)` reads and validates the CSV and converts the column types. Any problem raises `DataFileError` (exit code 1).
4. `ANALYSES["top10"]` dispatches to `run_top10(args, games)`.
5. `improvement.most_improved(games, tc, limit=10)`:
   1. keeps only the games in `tc` (**planned change, see section 6**: do this *before* reshaping),
   2. reshapes them to one row per (game, player) with `dataset.player_games()`,
   3. sorts the rows chronologically (by `timestamp`, then file order),
   4. runs `groupby("player")` with `first(pre_elo)`, `last(post_elo)` and `size()`,
   5. calculates `improvement = final − initial`,
   6. sorts by `improvement` descending, then `player` ascending, and keeps the top `limit` rows.
6. `improvement.format_improvement_table()` renders an aligned text table, and `run_top10` prints it.

## 4. Module responsibilities and interfaces

### `chess_analytics/improvement.py` (2.3)

```python
IMPROVEMENT_COLUMNS = ("player", "initial_rating", "final_rating", "improvement", "games_played")

def most_improved(games: pd.DataFrame, time_control: str, limit: int = 10) -> pd.DataFrame
    """Index named 'rank', 1..n.  Raises InvalidValueError for a bad time control or
    limit, or when there are no games in that time control."""

def format_improvement_table(table: pd.DataFrame) -> str
    """CLI presentation only."""
```

The GUI binds to `most_improved()` directly. Each row of the result maps to one `ttk.Treeview` row, and `IMPROVEMENT_COLUMNS` can serve as the column ids.

### `chess_analytics/dataset.py` (shared, from 2.1)

| Function | Used by 2.3 for |
|---|---|
| `load_games(path)` | loading and validating the data file |
| `player_games(games)` | the white/black long format with `pre_elo`/`post_elo` per player |
| `validate_time_control(tc)` | one shared definition of the legal values |
| `TIME_CONTROLS` | the GUI drop-down values |

### `chess_analytics/cli.py`

`run_top10(args, games) -> int` is registered in `ANALYSES` as `"top10"`. The 2.2 and 2.4 handlers register the same way, so `main()` never needs to change.

### `chess_analytics/errors.py`

| Situation | Exception | CLI | GUI |
|---|---|---|---|
| unknown or invalid time control | `InvalidValueError` | exit 1 (or exit 2 from argparse) | `messagebox.showerror`, then continue |
| no games in that time control | `InvalidValueError` | exit 1 | same |
| data file missing, unreadable or malformed | `DataFileError` | exit 1 | same |
| missing `--time-control` | `UsageError` | exit 2 with usage | n/a: the GUI drop-down always has a value |

## 5. Algorithm decisions

| Decision | Choice | Reason |
|---|---|---|
| Rating pool | per time control | lichess keeps separate bullet, blitz and rapid ratings, so mixing them makes no sense |
| "First" and "last" | by timestamp, with ties in file order (stable sort) | lichess files are chronological, but sorting makes it correct even for merged files |
| A player with 1 game | included; improvement is that game's RatingDiff | the spec doesn't exclude them. See open question Q1 |
| Equal improvements | ordered by player name | the output is deterministic, so tests and the video are repeatable |
| Missing RatingDiff | already counted as 0 during preprocessing | see `DATA_CLEANING_LOG.md` |
| Vectorised pandas `groupby` | instead of a Python loop per player | measured at 1.2 s for blitz on the 549k-game small dataset (plus 2.3 s to load the CSV) |

**Sample-data caveat:** the course files are samples, so a player's "first" and "last" games can be weeks apart in their real history. That produces jumps such as +1071 in 2 games. The formula is correct, and the report explains this (see the log entry for 2026-11-23).

## 6. Planned changes

1. **Filter before reshaping (memory).** On the one-week file (20.5M games), `player_games()` builds about 41M rows for **all** time controls before 2.3 filters to one. Filtering `games` by time control first roughly halves or thirds the peak memory and the time.
   ```python
   subset = games[games["time_control"] == time_control]
   rows = player_games(subset)
   ```
2. **Load only the columns needed.** Add an optional `columns=` argument to `load_games()` (passed to `pd.read_csv(usecols=...)`). 2.3 needs `timestamp, time_control, white, black, white_elo, black_elo, white_post_elo, black_post_elo`, so it skips `opening` and `game_rating`. 2.2 already does this in its own loader: measured on `small.csv`, its 3-column load takes **0.29 s**, against **2.3 s** for our full load. Validation then checks only the requested columns.
3. **A shared filtering helper: adopt 2.2's `GameFilter` and `select_games`.** These already implement "None means unbounded or all" and inclusive rating bounds, which is exactly what this item needed. They move into `dataset.py` so 2.2 and 2.3 share them, and 2.3 calls `select_games(games, GameFilter(time_control=tc))`. See section 7.
4. **A `--limit N` CLI option** (optional extra): `most_improved` already takes `limit`, so it's a single argparse line. It's nice for the demo, but not required.
5. **A GUI contract for the 2.5 owner:** call `most_improved` in a worker thread for large files, and catch `ChessAppError` to show `str(exc)`.

## 7. Integration with 2.2 (opening popularity)

### 7.1 What 2.2 delivers

Files: `opening_popularity.py`, its own `cw2.py`, and 5 sample charts. The 2.2 module has three layers:

| Function / class | Role | Verdict |
|---|---|---|
| `GameFilter(time_control, min_rating, max_rating)` | frozen dataclass of user filters. `None` means no restriction, rating bounds are inclusive, and it validates the time control and min ≤ max. Has a `describe()` method for chart titles | **Keep, and move to `dataset.py`** so 2.3 can use it |
| `select_games(games, game_filter)` | boolean mask filter | **Keep, and move to `dataset.py`** |
| `load_games(path)` | reads only `time_control, game_rating, opening` with `usecols` | **Replace** with the shared `dataset.load_games(path, columns=...)`, and adopt its `usecols` idea for everyone |
| `opening_popularity(games, filter, threshold=1.0)` | pure function that returns `(percent Series, total_games)` | **Keep as is** |
| `draw_popularity(ax, shares, filter, total)` | draws onto a given matplotlib `Axes`, so it works in both the CLI and the GUI | **Keep as is**; it's a good pattern for the 2.5 owner |
| `DataFileError` | its own exception class | **Replace** with `chess_analytics.errors.DataFileError` |
| its `cw2.py` | separate argparse CLI with `--raw-data` as a stub that raises `NotImplementedError` | **Merge** into our `cli.py` (7.3) |

**Compatibility check (2026-11-29):** 2.2's code loads our 2.1 output (`small.csv`, 548,735 games) unchanged. It gives 29 openings above 1% for blitz games rated 1500 to 1800, led by Sicilian Defense at 11.0%. **The 2.1 → 2.2 data contract works.**

### 7.2 Target layout after merging

```
cw2.py                         single entry point (ours): no args → GUI, else cli.main()
chess_analytics/
  errors.py                    ChessAppError, DataFileError, InvalidValueError (also a ValueError)
  dataset.py                   load_games(path, columns=None), GameFilter, select_games,
                               player_games, list_players, list_openings, TIME_CONTROLS
  preprocessing.py   (2.1)     unchanged
  openings.py        (2.2)     opening_popularity(), draw_popularity()  ← from opening_popularity.py
  improvement.py     (2.3)     most_improved() uses select_games() before player_games()
  similarity.py      (2.4)     most_similar(games, name, metric); METRICS registry shared by CLI and GUI
  cli.py                       one parser; ANALYSES registry with a handler and required columns
  gui.py             (2.5)     reuses GameFilter, draw_popularity, most_improved, most_similar
```

### 7.3 Interface changes

```python
# errors.py: one exception works for both callers
class InvalidValueError(ChessAppError, ValueError): ...
# GameFilter.__post_init__ raises InvalidValueError, so the CLI and GUI catch
# ChessAppError, and any 2.2 code that still catches ValueError keeps working.

# dataset.py
def load_games(path, columns: Sequence[str] | None = None) -> pd.DataFrame
    # columns=None loads everything (as today); otherwise usecols=columns,
    # and only those columns are validated.

# cli.py: the registry declares which columns each analysis needs
@dataclass(frozen=True)
class Analysis:
    handler: Callable[[argparse.Namespace, pd.DataFrame], int]
    columns: tuple[str, ...]

ANALYSES = {
    "top10":            Analysis(run_top10, IMPROVEMENT_INPUT_COLUMNS),
    "popular_openings": Analysis(run_popular_openings, OPENINGS_INPUT_COLUMNS),
}
# main(): games = load_games(args.datafile, columns=analysis.columns)

# improvement.py
IMPROVEMENT_INPUT_COLUMNS = ("timestamp", "time_control", "white", "black",
                             "white_elo", "black_elo", "white_post_elo", "black_post_elo")
def most_improved(games, time_control, limit=10):
    tc = validate_time_control(time_control)
    rows = player_games(select_games(games, GameFilter(time_control=tc)))
    ...
```

CLI merge steps:
1. Add `--popular-openings` to our `which` mutually exclusive group, and add `--min-rating`/`--max-rating` as `type=int` arguments.
2. Move the min > max check into `_validate()`.
3. Move 2.2's `run_popular_openings` into `cli.py` unchanged, apart from taking `games` as a parameter. It keeps the lazy `import matplotlib.pyplot`.
4. Delete 2.2's `cw2.py`.

The 2.3 code and CLI behaviour don't change, except that loading is faster.

### 7.4 Issues found in the 2.2 code

All of these are resolved by the merge above, and logged in `DATA_CLEANING_LOG.md`.

| # | Issue | Effect | Fix in merge |
|---|---|---|---|
| 1 | `except ValueError` comes before `except pd.errors.ParserError`, but `ParserError` is a subclass of `ValueError` | a malformed CSV is reported as "not a preprocessed data file: expected columns…" instead of the real parse error. Reproduced with a broken quote. This is the same pitfall we fixed in 2.1 on 2026-11-22 | the shared `load_games` already orders its handlers correctly |
| 2 | its `--raw-data` path raises `NotImplementedError` | a traceback on the CLI | the merged CLI uses our `run_preprocessing` |
| 3 | `GameFilter` raises a plain `ValueError` | safe in its CLI (argparse `choices` validates first), but a GUI catching `ChessAppError` would miss it | `InvalidValueError(ChessAppError, ValueError)` |
| 4 | the time control is case-sensitive (`--time-control=Blitz` is rejected) and ours is case-insensitive | inconsistent behaviour between commands | use the shared `_time_control` argparse type |
| 5 | two separate `cw2.py` files with different parsers | the spec requires one program | one parser in `cli.py` |
| 6 | Ctrl+C and memory errors aren't handled | a traceback on very large files | already handled in our `cli.main()` |

No problems were found in the analysis logic itself. The threshold applies after normalising, categorical zero-count openings are removed, and the bounds are inclusive.

### 7.5 What this gives the 2.5 (GUI) owner

* Time control: a read-only `ttk.Combobox` with the values `TIME_CONTROLS` (plus "All" for 2.2).
* 2.2: build a `GameFilter` from the widgets, catch `ChessAppError`, call `opening_popularity()`, then `draw_popularity(fig.add_subplot(), …)` on a `FigureCanvasTkAgg`.
* 2.3: `most_improved(games, tc)` goes into a `ttk.Treeview`.
* Load the data once with `load_games(path)` (all columns) and share it across tabs.

## 8. Tests

Existing tests in `tests/test_cw2.py`:

* first pre-game rating and last post-game rating, across white and black games
* games in other time controls are ignored
* chronological order is used, not file order
* limit is 10, and ranking is by improvement
* an invalid time control, or a time control with no games, raises `InvalidValueError`
* CLI end to end, plus usage and runtime errors (exit codes 1 and 2, no tracebacks)

To add with the planned changes:

* tie-break by name for equal improvements
* a player with a single game
* identical timestamps keep file order
* `GameFilter`/`select_games` boundaries (inclusive min and max, `None` meaning unbounded, min > max rejected)
* 2.2 tests moved into the shared suite: threshold at exactly 1%, an empty selection, and a malformed CSV giving the right message (issue 1)
* `load_games(columns=...)` rejects a file that's missing a requested column
* a regression check that results are unchanged after change 1 (same top 10 on `small.csv`)

## 9. Open questions

* **Q1.** Should players with only one game in the time control be excluded, or should there be a minimum game count? The spec doesn't say. The current answer is to include them, and the report should mention it.
* **Q2.** Is the 2.2 owner happy for `GameFilter`/`select_games` to move into `dataset.py` and `opening_popularity.py` to become `chess_analytics/openings.py`, and who does the merge? Recommended: Taha does the merge, since 2.1 owns `cli.py`, and credits the 2.2 owner's design in the report.
* **Q3.** Should the CLI print a note under the table about the sample-data caveat, or should that go only in the report?
