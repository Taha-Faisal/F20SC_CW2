"""Chess game metadata analytics for F20SC Coursework 2.

Sub-modules
-----------
errors         Exception hierarchy shared by the CLI and the GUI.
pgn_reader     Opens (optionally Zstandard compressed) PGN files and streams
               the header block of each game.
preprocessing  Turns raw lichess PGN headers into the compact preprocessed
               CSV format (requirement 2.1).
dataset        Loads and validates a preprocessed file into a pandas
               DataFrame; the single entry point other features build on.
openings       Opening popularity analysis and bar chart (requirement 2.2).
improvement    Most improved players analysis (requirement 2.3).
cli            Command line parsing and dispatch used by ``cw2.py``.
"""
