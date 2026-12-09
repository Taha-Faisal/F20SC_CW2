# CW2 shared interface: notes for teammates

Taha's parts are **2.1 data preprocessing** and **2.3 most improved players**.
This note explains the shared code that 2.2, 2.4 and 2.5 are built on, and how to extend it.

## Requirements

* Python 3.10 or newer
* `pip install -r requirements.txt` (pandas, matplotlib, and zstandard, which isn't needed on Python 3.14+ because it has `compression.zstd` built in)
* The GUI needs `tkinter`, which ships with python.org installers.

Run the tests with `python -m unittest discover tests`.

## Layout

```
cw2.py                      entry point: no arguments -> GUI, otherwise -> CLI
chess_analytics/
  errors.py                 ChessAppError > DataFileError, InvalidValueError
  pgn_reader.py             open_pgn(), iter_game_headers(): streams .pgn / .pgn.zst headers
  preprocessing.py          2.1: preprocess(raw, out, progress_callback) -> PreprocessStats
  dataset.py                preprocessed format + load_games() and helpers   <- start here
  openings.py               2.2: opening_popularity(games, GameFilter), draw_popularity(ax, result)
  improvement.py            2.3: most_improved(games, time_control, limit=10)
  similarity.py             2.4: most_similar(games, name, metric), METRICS registry
  cli.py                    argparse wiring, ANALYSES registry, error reporting
  gui.py                    2.5: tkinter GUI, started by cw2.py with no arguments
  gui_support.py            GUI helpers without tkinter: background tasks, rating fields, player search
docs/
  DATA_CLEANING_LOG.md      cleaning rules + dated log of issues and fixes
tests/
  test_*.py                 unit tests (86 in 8 files; test_cw2.py holds the shared helpers)
  make_sample_data.py       generates lichess-style test PGN (.pgn or .pgn.zst)
```

## Preprocessed data format

UTF-8 CSV with a header row and one row per game (gzip compressed if the output name ends in `.gz`).
Only bullet, blitz and rapid games are kept.

| column | type | meaning |
|---|---|---|
| timestamp | `YYYY-MM-DD HH:MM:SS` | UTC, from UTCDate + UTCTime |
| time_control | text | `bullet` / `blitz` / `rapid` (estimated duration = initial + 40 × increment) |
| white, black | text | player names |
| white_elo, black_elo | int | pre-game ratings |
| white_post_elo, black_post_elo | int | pre-game rating + RatingDiff (a missing diff counts as 0) |
| game_rating | float | (white_elo + black_elo) / 2 |
| opening | text | main opening name with the variation removed; `Unknown` if the header is missing or `?` |

Games are skipped (and counted in the summary by reason) when the time control is not one of the three, or when a name, Elo or date header is missing or malformed.

## Functions to use (all in `chess_analytics.dataset`)

```python
games = load_games(path)            # validated DataFrame; raises DataFileError
player_games(games)                 # one row per (game, player): player, colour, pre_elo,
                                    # post_elo, time_control, opening, timestamp (chronological)
list_players(games)                 # sorted names -> GUI drop-down for player names
list_openings(games)                # sorted openings -> GUI drop-down for openings
validate_time_control("Blitz")      # -> "blitz", or InvalidValueError
resolve_player_name(games, "bob")   # exact stored name, or InvalidValueError with suggestions
GameFilter("blitz", 1500, 1800)     # validated filter (None = unbounded, bounds inclusive)
select_games(games, game_filter)    # the games that pass it
TIME_CONTROLS                       # ("bullet", "blitz", "rapid")
```

* **2.2 openings:** filter `games` on `time_control` and `game_rating`, then `games["opening"].value_counts(normalize=True)`.
* **2.4 similarity:** `player_games(games)` gives per-player time-control counts and black openings (`colour == "black"`) directly via `groupby("player")`.
* **2.5 GUI:** call `preprocess(raw, out, progress_callback=f)` in a background thread (`f(games_read, games_kept)` fires every 10,000 games), and `most_improved(games, tc)` returns a DataFrame with columns `player, initial_rating, final_rating, improvement, games_played`, which fits straight into a `ttk.Treeview`. Catch `ChessAppError` and show `str(exc)` in a messagebox.

## Adding your CLI option

In `chess_analytics/cli.py`:

1. Add your flag in `build_parser()`. Put "which analysis" flags such as `--popular-openings` in the `which` mutually exclusive group.
2. Write `run_<name>(args, games) -> int`.
3. Register it in `ANALYSES`, keyed by the argparse `dest` (for example `"popular_openings": run_popular_openings`).
4. Add any extra combination checks to `_validate()`.

`main()` loads the data file once, dispatches to your handler, and turns any `ChessAppError` into a one-line error and exit code 1. Usage errors exit with code 2.

## GUI

`cw2.py` with no arguments imports `chess_analytics.gui` and calls its `main()`. To add a new analysis to the GUI, add a tab in `ChessAnalyticsApp.__init__`, run the analysis with `self._start_task(...)` (never directly in a button handler, so the window stays responsive), and show its result in the `on_done` callback. A new 2.4 similarity metric only needs its function and one `SimilarityMetric` entry in `similarity.METRICS`: the CLI flag and the GUI radio button are created from it. See [docs/GUI_2.5.md](docs/GUI_2.5.md).

## Design choices (for the report)

* **Header-only streaming parser instead of python-chess.** We only need metadata, so reading the `[Tag "Value"]` lines is enough. Lines are read as bytes, and only the 10 tags we need are decoded, so the long move-text lines are never decoded. It uses constant memory. On the course's small dataset (558,411 games, 274 MB .zst), preprocessing took 16 s, down from 38 s before profiling-guided tuning. A full python-chess parse of the moves would be much slower.
* **Compression is detected from the magic bytes**, not the file extension. It uses `compression.zstd` (3.14+) or falls back to `zstandard`.
* **CSV for the preprocessed file**: human readable, written in a stream, and fast to load with pandas. Categoricals are used for `time_control`/`opening` to save memory.
* **Most improved is calculated per time control**, because lichess keeps a separate rating for each one. Rows are sorted by timestamp, with ties kept in file order (a stable sort). Equal improvements are ordered by name.
* **Errors**: a custom exception hierarchy, so the CLI and GUI report the same messages differently. argparse is subclassed so usage errors go through the same path, and `allow_abbrev=False` stops `--top` being silently accepted as `--top10`.
