# Chess Analytics: lichess game metadata analysis

![Python](https://img.shields.io/badge/python-3.10%2B-blue)
![Tests](https://img.shields.io/badge/tests-97%20passing-brightgreen)
![Course](https://img.shields.io/badge/F20SC-Coursework%202-lightgrey)

A Python 3 application that turns raw [lichess](https://database.lichess.org/) game dumps into a compact dataset and analyses it through a command line interface (CLI) and a desktop GUI. It was built for Coursework 2 of F20SC Industrial Programming at Heriot-Watt University.

## Table of contents

- [Features](#features)
- [Requirements](#requirements)
- [Installation](#installation)
- [Quick start](#quick-start)
- [Usage](#usage)
  - [Graphical user interface](#graphical-user-interface)
  - [Command line interface](#command-line-interface)
  - [Exit codes](#exit-codes)
- [Preprocessed data format](#preprocessed-data-format)
- [Project structure](#project-structure)
- [Testing](#testing)
- [Documentation](#documentation)
- [Team and contributions](#team-and-contributions)
- [Licence and academic use](#licence-and-academic-use)

## Features

| Part | Feature | What it does |
|---|---|---|
| 2.1 | Data preprocessing | Streams a raw `.pgn` or `.pgn.zst` lichess dump (one game in memory at a time) and writes a CSV (`.csv` or `.csv.gz`) with players, ratings, time control category, game rating and main opening. Unusable games are skipped and counted by reason. |
| 2.2 | Opening popularity | Bar chart and table of every opening played in at least 1% of games, filtered by time control and game rating range. |
| 2.3 | Most improved players | Top 10 players by rating gain (post-game rating of their last game minus pre-game rating of their first) within one time control. |
| 2.4 | Player similarity | The 10 players most similar to a chosen player, by time format preferences or by favourite opening as black. Metrics live in one shared registry, so the CLI and GUI always offer the same choices. Results include a Games column, and ties are ordered by games played. |
| 2.5 | GUI | A tkinter window with one tab per task, embedded matplotlib charts, and preprocessing that runs in the background with a progress display. |
| 2.6 | Error handling | Clear messages for missing or malformed files, invalid options and unknown player names (with suggestions). A failed preprocessing run never overwrites an existing output file. |

Time controls are classified from the estimated game duration, `initial + 40 × increment` seconds: bullet is 30 to under 180 s, blitz is 180 to under 480 s, and rapid is 480 to under 1500 s. Other games (ultrabullet, classical, correspondence) are skipped.

## Requirements

- Python 3.10 or newer
- [pandas](https://pandas.pydata.org/) 1.5 or newer
- [matplotlib](https://matplotlib.org/) 3.6 or newer
- [zstandard](https://pypi.org/project/zstandard/) 0.19 or newer, only on Python 3.13 and older (Python 3.14 has `compression.zstd` built in)
- tkinter for the GUI. It is included with the python.org installers; on Linux install `python3-tk`, and with Homebrew install `python-tk`.

## Installation

```bash
git clone https://github.com/Taha-Faisal/F20SC_CW2.git
cd F20SC_CW2

# optional but recommended: a virtual environment
python -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\activate

pip install -r requirements.txt
```

## Quick start

No real data to hand? Generate a small sample and run every analysis on it:

```bash
python tests/make_sample_data.py sample.pgn.zst 2000
python cw2.py --raw-data sample.pgn.zst --outfile processed/sample.csv.gz
python cw2.py --datafile processed/sample.csv.gz --time-control blitz --top10
```

Real monthly dumps are available from the [lichess open database](https://database.lichess.org/).

## Usage

`cw2.py` is the single entry point. Run it with no arguments for the GUI, or with arguments for the CLI.

### Graphical user interface

```bash
python cw2.py
```

The window has a data file bar at the top and one tab per task:

| Tab | What you can do |
|---|---|
| Preprocess (2.1) | Choose a raw `.pgn`/`.pgn.zst` file and an output file, then run preprocessing with live progress. The result can be opened for analysis straight away. |
| Opening popularity (2.2) | Pick a time control and rating range to draw the opening popularity chart. |
| Most improved (2.3) | Pick a time control to show the top 10 table. |
| Similar players (2.4) | Enter a player and choose a similarity metric to show the top 10 table. |

See [docs/GUI_2.5.md](docs/GUI_2.5.md) for the GUI design.

### Command line interface

```bash
# 2.1  Preprocess a raw lichess dump
python cw2.py --raw-data small.pgn.zst --outfile processed/small.csv.gz

# 2.2  Opening popularity (time control and rating bounds are optional)
python cw2.py --datafile processed/small.csv.gz --popular-openings \
              --time-control blitz --min-rating 1500 --max-rating 1800

# 2.3  Top 10 most improved players (time control is required)
python cw2.py --datafile processed/small.csv.gz --time-control blitz --top10

# 2.4  Top 10 most similar players (choose one metric)
python cw2.py --datafile processed/small.csv.gz --players-similar-to NAME --time-formats
python cw2.py --datafile processed/small.csv.gz --players-similar-to NAME --black-openings
```

| Option | Description |
|---|---|
| `--raw-data IN` | Raw lichess PGN file (`.pgn` or `.pgn.zst`) to preprocess |
| `--outfile OUT` | Where to save the preprocessed CSV (`.csv` or `.csv.gz`) |
| `--datafile FILE` | Preprocessed data file to analyse |
| `--time-control TC` | `bullet`, `blitz` or `rapid` |
| `--min-rating X`, `--max-rating Y` | Game rating bounds for `--popular-openings` |
| `--popular-openings` | Openings used in at least 1% of games (2.2) |
| `--top10` | The 10 most improved players; needs `--time-control` (2.3) |
| `--players-similar-to NAME` | The 10 players most similar to `NAME` (2.4) |
| `--time-formats` | Similarity by bullet/blitz/rapid mix |
| `--black-openings` | Similarity by favourite opening as black |

Run `python cw2.py --help` for the full list.

Example output:

```text
Top 10 most improved blitz players

Rank  Player    Initial  Final  Change  Games
----  --------  -------  -----  ------  -----
   1  player24     1345   1488    +143     14
   2  player28     1009   1131    +122     20
```

### Exit codes

| Code | Meaning |
|---|---|
| `0` | Success |
| `1` | Error while running (for example a missing or malformed data file, or an unknown player) |
| `2` | Invalid command line usage |

## Preprocessed data format

A UTF-8 CSV (gzip compressed when the name ends in `.gz`) with a header row and one row per game, in the original chronological order:

| Column | Type | Meaning |
|---|---|---|
| `timestamp` | text | `YYYY-MM-DD HH:MM:SS` in UTC, from `UTCDate` and `UTCTime` |
| `time_control` | text | `bullet`, `blitz` or `rapid` |
| `white`, `black` | text | Player names |
| `white_elo`, `black_elo` | int | Pre-game ratings |
| `white_post_elo`, `black_post_elo` | int | Post-game ratings (`Elo + RatingDiff`; a missing diff counts as 0) |
| `game_rating` | float | Average of the two pre-game ratings |
| `opening` | text | Main opening name with the variation removed (`Unknown` if missing) |

Raw dumps and processed CSVs are not stored in the repository (see `.gitignore`) because of their size. The full cleaning rules and a dated log of data issues are in [docs/DATA_CLEANING_LOG.md](docs/DATA_CLEANING_LOG.md).

## Project structure

```text
F20SC_CW2/
├── cw2.py                      # entry point: GUI with no arguments, CLI otherwise
├── requirements.txt
├── chess_analytics/
│   ├── pgn_reader.py           # streaming PGN header reader, .zst detection
│   ├── preprocessing.py        # 2.1 raw PGN to CSV
│   ├── dataset.py              # shared data format, loader, validation and filters
│   ├── openings.py             # 2.2 opening popularity
│   ├── improvement.py          # 2.3 most improved players
│   ├── similarity.py           # 2.4 similarity metrics and shared METRICS registry
│   ├── cli.py                  # command line interface
│   ├── gui.py                  # 2.5 tkinter GUI
│   ├── gui_support.py          # GUI helpers (background tasks, input parsing, player search)
│   └── errors.py               # 2.6 application error types
├── tests/
│   ├── make_sample_data.py     # generates lichess-style sample data
│   └── test_*.py               # unit and regression tests
├── docs/                       # design notes and data cleaning log
└── INTERFACE_NOTES.md          # guide to the shared code for contributors
```

## Testing

The test suite uses the standard library `unittest` and needs no real data, because it generates its own sample files.

```bash
python -m unittest discover tests
```

All 97 tests pass on Python 3.13. A few GUI tests are skipped automatically when tkinter or a display is unavailable.

## Documentation

- [INTERFACE_NOTES.md](INTERFACE_NOTES.md): how the shared code fits together and how to add an analysis
- [docs/ARCHITECTURE_2.3.md](docs/ARCHITECTURE_2.3.md): design of the most improved players analysis
- [docs/GUI_2.5.md](docs/GUI_2.5.md): design of the GUI
- [docs/DATA_CLEANING_LOG.md](docs/DATA_CLEANING_LOG.md): cleaning rules and a dated log of issues and fixes

## Team and contributions

| Member | GitHub | Main responsibilities |
|---|---|---|
| Taha Faisal | [@Taha-Faisal](https://github.com/Taha-Faisal) | 2.1 Data preprocessing, 2.3 Most improved players |
| Danish Nadeem | [@Danish-Nadeem24](https://github.com/Danish-Nadeem24) | 2.2 Opening popularity, 2.5 GUI |
| Geona Dsouza | [@Ace3r3x](https://github.com/Ace3r3x) | 2.4 Player similarity, 2.6 Error handling |

## Licence and academic use

This repository is coursework submitted for F20SC Industrial Programming at Heriot-Watt University. It is shared for assessment and is not licensed for reuse. Game data comes from the [lichess open database](https://database.lichess.org/), released under the [Creative Commons CC0](https://creativecommons.org/publicdomain/zero/1.0/) licence.
