# Data cleaning log (requirements 2.1 and 2.3)

This is a running record of how the raw lichess data is cleaned, the problems we hit, and how we fixed them.
Add new entries at the bottom, newest last, each with a date.

## Cleaning rules

Each raw game is a PGN header block followed by its moves. Only the header block is read. A game is either turned into one CSV row or skipped, and every skip is counted with its reason.

| Field | Rule | Why |
|---|---|---|
| Players | `White` and `Black` headers, kept as written | Needed by every analysis. A game with a missing name is skipped. |
| Pre-game ratings | `WhiteElo` and `BlackElo` as integers | Spec 2.1. A missing (`?`) or non-numeric value skips the game, because no rating analysis is possible without it. |
| Post-game ratings | `WhiteElo + WhiteRatingDiff` and `BlackElo + BlackRatingDiff` | Spec 2.1. A **missing** RatingDiff counts as 0, meaning the rating didn't change, so the game isn't thrown away. A malformed one skips the game. |
| Game rating | `(WhiteElo + BlackElo) / 2`, stored as a float | Spec 2.1. It can end in .5, so it isn't rounded. |
| Time control | Estimated duration = `initial + 40 × increment`. Bullet is 30 to under 180 s, blitz is 180 to under 480 s, rapid is 480 to under 1500 s (lower bound included, upper excluded). | Spec 2.1. Anything else is skipped. That covers ultrabullet (under 30 s), classical (1500 s and over) and correspondence games (`TimeControl "-"`, logged as "non-standard TimeControl"). |
| Opening | The text before the first `:`, trimmed. A missing or `?` value becomes `Unknown`. | Spec 2.1 keeps only the main opening name, not the variation. `Unknown` keeps the game, since it's still useful for rating analyses. |
| Timestamp | `UTCDate` (`2026.08.01`) + `UTCTime` (`00:00:01`) becomes `2026-08-01 00:00:01` | One sortable column. A missing or malformed value skips the game. |

The output is a CSV with a header row in this column order: `timestamp, time_control, white, black, white_elo, black_elo, white_post_elo, black_post_elo, game_rating, opening`. See `INTERFACE_NOTES.md` for the full format.

**Top 10 most improved (2.3).** Within one time control, a player's improvement is the post-game rating of their last game minus the pre-game rating of their first game. Games are ordered by timestamp, and games with the same timestamp keep their file order. Players with equal improvement are ordered by name. It's calculated per time control because lichess keeps a separate rating for each one.

## Log

### 2026-11-22: first version, built without real data
- **Issue:** the course dataset site and database.lichess.org were blocked from the development machine, so no real data was available.
  **Resolution:** wrote `tests/make_sample_data.py`, which generates lichess-style PGN as plain text or .zst. It deliberately includes awkward cases: escaped quotes in names (`Quote\"Man`), a player called `NA`, `?` openings, correspondence (`-`) and out-of-range time controls.
- **Decision:** to read only the headers with our own streaming parser instead of parsing every move with python-chess. Only metadata is needed, memory stays constant (one game at a time), and it's much faster.
- **Decision:** to detect compression from the file's first bytes (the Zstandard "magic number"), not its extension. It uses `compression.zstd` on Python 3.14+ and falls back to the `zstandard` package.
- **Pitfall avoided:** by default pandas reads text such as `NA` or `null` as a missing value, which would turn a player called "NA" into an empty name. **Prevention:** load with `keep_default_na=False`, and a test covers it.
- **Bug caught before release:** the CSV loader's `except ValueError` clause sat above the `except pandas.errors.ParserError` clause. Since `ParserError` is a subclass of `ValueError`, the more specific error message could never be shown. **Fix:** reordered the handlers.
- **Decision:** a raw .zst passed where a preprocessed CSV is expected (or the reverse) now gives a clear error that names the missing columns and suggests running `--raw-data`/`--outfile` first, rather than a pandas traceback.
- 19 unit tests, all passing on Python 3.12 and 3.13.

### 2026-11-23: first run on real data (`small.pgn.zst`)
- **Input:** 274 MB .zst, 558,411 games from August 2026.
- **Result:** 548,735 kept and 9,676 skipped (9,111 were not bullet/blitz/rapid, 565 had a non-standard TimeControl). No games had missing ratings, names or dates. Nothing broke on the real data.
- **Issue: speed.** The first run took 38 s, about 15,000 games a second. That's too slow for the larger week and month files. Profiling showed the time went on per-line work, not decompression (just decompressing and scanning the file took 3.6 s).
  **Resolution:**
  1. Read lines as bytes and decode only header lines, so the long move-text lines with clock and eval comments are never decoded.
  2. Decode only the 10 tags we need.
  3. Replace the regular expression for tag lines with plain string operations.
  4. Use `datetime.fromisoformat` instead of `strptime`.
  5. Build each CSV row by hand instead of `dataclasses.astuple`, which deep-copies.

  **Result:** 16 s, with byte-for-byte identical output (checked with `cmp`). A new test covers the tag filtering, for 20 tests in total.
- **Observation (not a bug):** the top 10 includes very large jumps from only 2 or 3 games, for example Isabella_FU at +1071 in 2 blitz games. Checking the rows showed that the data file is a **sample** of lichess games, so most of each player's games are missing. Isabella_FU went from 1500 to 1654 in their first game here, and was already at 2583 by their next game in the file. The formula follows the spec, and the report should explain this caveat.

### 2026-11-23: full runs on Taha's PC

| Dataset | Games kept | Games skipped | Time | CSV size |
|---|---:|---:|---:|---:|
| `small.pgn.zst` | 548,735 | 9,676 | 11 s | 51 MB |
| 2026-08-01 (one day) | 3,081,891 | 42,158 | 52 s | 288 MB |
| 2026-08-01 to 2026-08-07 (one week) | 20,481,275 | 363,247 | 6.6 min | 1.9 GB |

- Nearly all skipped games were classical, ultrabullet or correspondence, or had a non-standard TimeControl.
- The blitz top 10 ran without errors on all three.
- **Minor issue:** a leftover duplicate CSV was locked by OneDrive while it was syncing. **Resolution:** the duplicate was deleted once the sync finished. *Tip:* write large output files outside OneDrive-synced folders, or pause syncing, so the 1.9 GB file isn't uploaded halfway through being written.

### 2026-11-29: review of the 2.2 (opening popularity) code
- **Compatibility:** the 2.2 code reads our 2.1 output (`small.csv`) unchanged. Blitz games rated 1500 to 1800 give 79,595 games and 29 openings above 1%, led by Sicilian Defense at 11.0%. The preprocessed format works as a shared contract.
- **Issue:** the 2.2 loader catches `ValueError` before `pandas.errors.ParserError`, so a malformed CSV is wrongly reported as "expected columns…" (reproduced with a broken quote). This is the same ordering bug we fixed in 2.1 on 2026-11-22. **Resolution (planned):** 2.2 switches to the shared `dataset.load_games()`.
- **Issue:** two separate `cw2.py` files, and 2.2's `--raw-data` path is a stub that raises `NotImplementedError`. **Resolution (planned):** merge into one CLI (`chess_analytics/cli.py`).
- **Issue:** the 2.2 `GameFilter` raises a plain `ValueError`, and its time control is case-sensitive while ours isn't. **Resolution (planned):** `InvalidValueError` subclasses both `ChessAppError` and `ValueError`, and one shared time-control parser is used.
- **Improvement taken from 2.2:** loading only the needed columns (`usecols`) takes 0.29 s against 2.3 s for a full load on `small.csv`. **Planned:** `load_games(path, columns=...)` for every analysis.
- Full details are in `ARCHITECTURE_2.3.md` section 7.

### 2026-12-08: review and merge of Danish's 2.2 and 2.5 branches
Merged PR #1 (2.2 opening popularity) and then PR #2 (2.5 GUI) into `main`. With both merged, 62 tests pass on Python 3.12 (with tkinter, including the GUI smoke test under a virtual display) and on 3.13 (no tkinter, so the GUI smoke test is skipped).
- **Check:** `--popular-openings --time-control blitz --min-rating 1500 --max-rating 1800` on `small.pgn.zst` (548,735 games kept) gives 79,595 games and 29 openings at or above 1%, led by Sicilian Defense at 11.01%. That matches the 2026-11-29 check of the standalone 2.2 code.
- **Resolved by the merge (planned on 2026-11-29):** 2.2 now uses the shared `load_games()`, so the malformed-CSV message is right. There is one CLI. `InvalidValueError` is also a `ValueError`. The time control is case-insensitive. `GameFilter`/`select_games` now live in `dataset.py`.
- **Issue (2.2 branch on its own):** `openings.py` imported matplotlib at the top, so every CLI command, `--top10` included, crashed if matplotlib wasn't installed. min > max also exited with code 1 instead of the usage-error code 2. **Resolution:** both were already fixed in the 2.5 commit (a lazy import with a friendly error, and the check moved to `_validate()`), so `main` never shipped the problem for long.
- **Minor, left as is:** the CLI accepts a negative `--min-rating` (for example `-5`), which acts like no lower bound. The GUI only accepts 0 to 4000.
- **Not done yet (optional):** `load_games(columns=...)` and `most_improved` using `select_games` (performance only). The 2.5 notes leave these for the 2.1/2.3 owner.
- **GUI run:** the full flow works on the real file: preprocess (progress updates live, then the file auto-loads), opening chart, most improved table, and both similarity metrics. Screenshots are in the project files under `cw2/gui_screenshots/`.
