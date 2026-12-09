# F20SC Coursework 2: chess game analytics

Python 3 tool that analyses lichess chess game metadata, with a command line interface and a GUI.

Team: Taha Faisal, Danish Nadeem, Geona Dsouza.

| Part | Owner | Status |
|---|---|---|
| 2.1 Data preprocessing | Taha | done (`chess_analytics/preprocessing.py`) |
| 2.2 Opening popularity | Danish | done (`chess_analytics/openings.py`) |
| 2.3 Most improved players | Taha | done (`chess_analytics/improvement.py`) |
| 2.4 Similarity | Geona | done (`chess_analytics/similarity.py`) |
| 2.5 GUI | Danish | done (`chess_analytics/gui.py`, `gui_support.py`) |
| 2.6 Error handling | Geona | done (`errors.py`, validation and recovery in `dataset.py`, `pgn_reader.py`, `preprocessing.py`, `cli.py`, `similarity.py`, `gui.py` and `gui_support.py`) |

## Setup

Python 3.10 or newer. The GUI needs tkinter, which is included with the python.org installers.

```
pip install -r requirements.txt
```

## Usage

```
# 2.1 preprocess a raw lichess dump into a CSV
python cw2.py --raw-data small.pgn.zst --outfile processed/small.csv.gz

# 2.2 opening popularity bar chart (time control and rating bounds are optional)
python cw2.py --datafile processed/small.csv.gz --popular-openings --time-control blitz --min-rating 1500 --max-rating 1800

# 2.3 top 10 most improved players
python cw2.py --datafile processed/small.csv.gz --time-control blitz --top10

# 2.4 the 10 players most similar to a player (choose one metric)
python cw2.py --datafile processed/small.csv.gz --players-similar-to NAME --time-formats
python cw2.py --datafile processed/small.csv.gz --players-similar-to NAME --black-openings

# GUI
python cw2.py
```

Run `python cw2.py --help` for all options.

## Tests

```
python -m unittest discover tests
```

## Data

Raw `.pgn.zst` files and processed CSVs are **not** in the repo (see `.gitignore`); they are shared on OneDrive.

## Docs

* [INTERFACE_NOTES.md](INTERFACE_NOTES.md): how to plug your part into the shared code (start here)
* [docs/ARCHITECTURE_2.3.md](docs/ARCHITECTURE_2.3.md): design of 2.3
* [docs/GUI_2.5.md](docs/GUI_2.5.md): design of the GUI (2.5) and how 2.2 was merged
* [docs/DATA_CLEANING_LOG.md](docs/DATA_CLEANING_LOG.md): cleaning rules and dated log of issues and fixes
