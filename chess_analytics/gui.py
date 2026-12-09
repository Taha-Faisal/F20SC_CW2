"""Graphical user interface (requirement 2.5), started by running ``cw2.py``
with no arguments.

The window has a data-file bar at the top and one tab per task:

* Preprocess (2.1)          raw lichess file -> preprocessed CSV, with progress
* Opening popularity (2.2)  bar chart embedded in the window
* Most improved (2.3)       top 10 table for a time control
* Similar players (2.4)     top 10 table for a player and a similarity metric

Design notes
------------
* The GUI only gathers input and presents results.  All processing is done
  by the same functions the CLI uses (``preprocess``, ``opening_popularity``,
  ``most_improved``, ``most_similar``), so both front ends always agree.
* Slow work (loading a file, preprocessing, the analyses) runs on a worker
  thread via :class:`gui_support.BackgroundTasks`, so the window stays
  responsive.  Widgets are only touched from the GUI thread.
* Input is restricted to legal values: time controls come from read-only
  drop-downs, rating fields accept digits only, and players are picked from
  a searchable list of the names in the loaded data.
* Every :class:`ChessAppError` (bad file, bad value...) and every unexpected
  error is shown in a dialog; the user can then carry on.
"""

from __future__ import annotations

import sys
import tkinter as tk
import traceback
from pathlib import Path
from tkinter import filedialog, messagebox, ttk
from typing import Any, Callable, Optional

import pandas as pd

from .dataset import TIME_CONTROLS, GameFilter, list_players, load_games
from .errors import ChessAppError, InvalidValueError
from .gui_support import (
    MAX_RATING, BackgroundTasks, PlayerIndex, ProgressReporter, is_partial_rating, parse_rating,
)
from .improvement import IMPROVEMENT_COLUMNS, most_improved
from .openings import OpeningPopularity, draw_popularity, opening_popularity
from .preprocessing import PreprocessStats, preprocess
from .similarity import METRICS, SimilarityMetric, most_similar

APP_TITLE = "Chess Analytics — F20SC Coursework 2"

#: Drop-down entry meaning "no time control restriction" (2.2 only).
ALL_TIME_CONTROLS = "All time controls"

#: How often (ms) the GUI checks for results from the worker thread.
POLL_INTERVAL_MS = 100

#: Delay (ms) after the last keystroke before the player list is filtered.
SEARCH_DELAY_MS = 250

#: Similarity metrics offered in the GUI: radio-button label -> metric (2.4).
#: Built from similarity.METRICS, so a new metric appears here automatically.
SIMILARITY_METRICS: dict[str, SimilarityMetric] = {
    metric.label: metric for metric in METRICS.values()
}

RAW_FILE_TYPES = [("Lichess PGN files", "*.pgn *.zst"), ("All files", "*")]
DATA_FILE_TYPES = [("Preprocessed data", "*.csv *.gz"), ("All files", "*")]


class ChessAnalyticsApp(ttk.Frame):
    """The main window's contents."""

    def __init__(self, root: tk.Tk) -> None:
        super().__init__(root, padding=8)
        self.root = root
        self.tasks = BackgroundTasks()
        self.games: Optional[pd.DataFrame] = None
        self.players: Optional[PlayerIndex] = None
        self._search_job: Optional[str] = None
        self._poll_job: Optional[str] = None
        self._closing = False
        #: buttons disabled while a task runs / until data is loaded
        self._task_buttons: list[ttk.Button] = []
        self._analysis_buttons: list[ttk.Button] = []

        self.grid(sticky="nsew")
        root.columnconfigure(0, weight=1)
        root.rowconfigure(0, weight=1)
        self.columnconfigure(0, weight=1)
        self.rowconfigure(1, weight=1)

        self._build_data_bar()
        notebook = ttk.Notebook(self)
        notebook.grid(row=1, column=0, sticky="nsew", pady=(8, 4))
        notebook.add(self._build_preprocess_tab(notebook), text="Preprocess (2.1)")
        notebook.add(self._build_openings_tab(notebook), text="Opening popularity (2.2)")
        notebook.add(self._build_improved_tab(notebook), text="Most improved (2.3)")
        notebook.add(self._build_similar_tab(notebook), text="Similar players (2.4)")
        self._build_status_bar()

        self._refresh_buttons()
        self._poll_job = self.after(POLL_INTERVAL_MS, self._poll_tasks)

    # ------------------------------------------------------------------ layout

    def _build_data_bar(self) -> None:
        bar = ttk.LabelFrame(self, text="Preprocessed data file", padding=6)
        bar.grid(row=0, column=0, sticky="ew")
        bar.columnconfigure(1, weight=1)
        button = ttk.Button(bar, text="Open data file…", command=self._choose_data_file)
        button.grid(row=0, column=0, padx=(0, 8))
        self._task_buttons.append(button)
        self.data_path_var = tk.StringVar(value="No file loaded")
        ttk.Label(bar, textvariable=self.data_path_var).grid(row=0, column=1, sticky="w")
        self.data_info_var = tk.StringVar(
            value="Open a preprocessed file (made in the Preprocess tab) to run the analyses."
        )
        ttk.Label(bar, textvariable=self.data_info_var, foreground="gray25").grid(
            row=1, column=0, columnspan=2, sticky="w", pady=(4, 0))

    def _build_status_bar(self) -> None:
        bar = ttk.Frame(self)
        bar.grid(row=2, column=0, sticky="ew")
        bar.columnconfigure(0, weight=1)
        self.status_var = tk.StringVar(value="Ready.")
        ttk.Label(bar, textvariable=self.status_var).grid(row=0, column=0, sticky="w")
        self.busy_bar = ttk.Progressbar(bar, mode="indeterminate", length=160)
        self.busy_bar.grid(row=0, column=1, sticky="e")
        self.busy_bar.grid_remove()

    def _build_preprocess_tab(self, parent: ttk.Notebook) -> ttk.Frame:
        tab = ttk.Frame(parent, padding=10)
        tab.columnconfigure(1, weight=1)
        tab.rowconfigure(5, weight=1)

        self.raw_path_var = tk.StringVar()
        self.out_path_var = tk.StringVar()
        rows = (("Raw lichess file (.pgn or .pgn.zst):", self.raw_path_var, self._choose_raw_file),
                ("Save preprocessed data as:", self.out_path_var, self._choose_output_file))
        for row, (label, variable, command) in enumerate(rows):
            ttk.Label(tab, text=label).grid(row=row, column=0, sticky="w", pady=3)
            ttk.Entry(tab, textvariable=variable, state="readonly").grid(
                row=row, column=1, sticky="ew", padx=6)
            button = ttk.Button(tab, text="Browse…", command=command)
            button.grid(row=row, column=2)
            self._task_buttons.append(button)

        self.load_after_var = tk.BooleanVar(value=True)
        ttk.Checkbutton(tab, text="Open the result for analysis when finished",
                        variable=self.load_after_var).grid(row=2, column=1, sticky="w", pady=4)
        button = ttk.Button(tab, text="Preprocess", command=self._run_preprocess)
        button.grid(row=3, column=1, sticky="w")
        self._task_buttons.append(button)

        self.preprocess_progress_var = tk.StringVar()
        ttk.Label(tab, textvariable=self.preprocess_progress_var).grid(
            row=4, column=1, sticky="w", pady=(6, 0))
        self.preprocess_summary = _read_only_text(tab, height=10)
        self.preprocess_summary.grid(row=5, column=0, columnspan=3, sticky="nsew", pady=(6, 0))
        return tab

    def _build_openings_tab(self, parent: ttk.Notebook) -> ttk.Frame:
        tab = ttk.Frame(parent, padding=10)
        tab.columnconfigure(0, weight=1)
        tab.rowconfigure(1, weight=1)

        controls = ttk.Frame(tab)
        controls.grid(row=0, column=0, sticky="w")
        ttk.Label(controls, text="Time control:").grid(row=0, column=0, sticky="w")
        self.openings_tc = ttk.Combobox(controls, state="readonly", width=18,
                                        values=(ALL_TIME_CONTROLS, *TIME_CONTROLS))
        self.openings_tc.current(0)
        self.openings_tc.grid(row=0, column=1, padx=(4, 16))

        check = (self.register(is_partial_rating), "%P")  # digits only, while typing
        self.min_rating = ttk.Spinbox(controls, from_=0, to=MAX_RATING, increment=100, width=7,
                                      validate="key", validatecommand=check)
        self.max_rating = ttk.Spinbox(controls, from_=0, to=MAX_RATING, increment=100, width=7,
                                      validate="key", validatecommand=check)
        ttk.Label(controls, text="Min game rating:").grid(row=0, column=2)
        self.min_rating.grid(row=0, column=3, padx=(4, 16))
        ttk.Label(controls, text="Max game rating:").grid(row=0, column=4)
        self.max_rating.grid(row=0, column=5, padx=(4, 16))
        button = ttk.Button(controls, text="Show chart", command=self._run_openings)
        button.grid(row=0, column=6)
        self._analysis_buttons.append(button)
        ttk.Label(controls, text="Leave a rating empty for no limit. Bounds are inclusive.",
                  foreground="gray25").grid(row=1, column=0, columnspan=7, sticky="w", pady=(4, 0))

        chart_area = ttk.Frame(tab)
        chart_area.grid(row=1, column=0, sticky="nsew", pady=(8, 0))
        chart_area.columnconfigure(0, weight=1)
        chart_area.rowconfigure(0, weight=1)
        self.figure: Any = None
        self.canvas: Any = None
        try:
            from matplotlib.backends.backend_tkagg import FigureCanvasTkAgg, NavigationToolbar2Tk
            from matplotlib.figure import Figure
        except ImportError:
            ttk.Label(chart_area, text="matplotlib is not installed, so charts cannot be shown.\n"
                                       "Install it with:  pip install matplotlib").grid()
            return tab
        self.figure = Figure(figsize=(9, 5), layout="constrained")
        self.canvas = FigureCanvasTkAgg(self.figure, master=chart_area)
        self.canvas.get_tk_widget().grid(row=0, column=0, sticky="nsew")
        toolbar_frame = ttk.Frame(chart_area)
        toolbar_frame.grid(row=1, column=0, sticky="ew")
        NavigationToolbar2Tk(self.canvas, toolbar_frame, pack_toolbar=True)  # zoom and save
        self._clear_chart()
        return tab

    def _build_improved_tab(self, parent: ttk.Notebook) -> ttk.Frame:
        tab = ttk.Frame(parent, padding=10)
        tab.columnconfigure(0, weight=1)
        tab.rowconfigure(1, weight=1)

        controls = ttk.Frame(tab)
        controls.grid(row=0, column=0, sticky="w")
        ttk.Label(controls, text="Time control:").grid(row=0, column=0)
        self.improved_tc = ttk.Combobox(controls, state="readonly", width=12, values=TIME_CONTROLS)
        self.improved_tc.current(TIME_CONTROLS.index("blitz"))
        self.improved_tc.grid(row=0, column=1, padx=(4, 16))
        button = ttk.Button(controls, text="Show top 10", command=self._run_improved)
        button.grid(row=0, column=2)
        self._analysis_buttons.append(button)

        columns = {"rank": ("Rank", 50), "player": ("Player", 220),
                   "initial_rating": ("Initial rating", 110), "final_rating": ("Final rating", 110),
                   "improvement": ("Improvement", 110), "games_played": ("Games played", 110)}
        frame, self.improved_tree = _table(tab, columns)
        frame.grid(row=1, column=0, sticky="nsew", pady=(8, 0))
        self.improved_caption_var = tk.StringVar()
        ttk.Label(tab, textvariable=self.improved_caption_var).grid(
            row=2, column=0, sticky="w", pady=(4, 0))
        return tab

    def _build_similar_tab(self, parent: ttk.Notebook) -> ttk.Frame:
        tab = ttk.Frame(parent, padding=10)
        tab.columnconfigure(1, weight=1)
        tab.rowconfigure(0, weight=1)

        # left: searchable list of players from the loaded data
        picker = ttk.LabelFrame(tab, text="1. Choose a player", padding=6)
        picker.grid(row=0, column=0, sticky="nsw", padx=(0, 10))
        picker.rowconfigure(2, weight=1)
        ttk.Label(picker, text="Search:").grid(row=0, column=0, sticky="w")
        self.player_search_var = tk.StringVar()
        self.player_search_var.trace_add("write", lambda *_: self._schedule_player_search())
        search = ttk.Entry(picker, textvariable=self.player_search_var, width=30)
        search.grid(row=1, column=0, columnspan=2, sticky="ew", pady=(0, 4))
        self.player_list = tk.Listbox(picker, height=16, width=32, exportselection=False,
                                      activestyle="dotbox")
        scroll = ttk.Scrollbar(picker, orient="vertical", command=self.player_list.yview)
        self.player_list.configure(yscrollcommand=scroll.set)
        self.player_list.grid(row=2, column=0, sticky="ns")
        scroll.grid(row=2, column=1, sticky="ns")
        self.player_list.bind("<<ListboxSelect>>", lambda _e: self._on_player_selected())
        self.player_list.bind("<Double-Button-1>", lambda _e: self._run_similar())
        self.player_count_var = tk.StringVar(value="No data loaded.")
        ttk.Label(picker, textvariable=self.player_count_var, foreground="gray25",
                  wraplength=230).grid(row=3, column=0, columnspan=2, sticky="w", pady=(4, 0))

        # right: metric, run button and results
        right = ttk.Frame(tab)
        right.grid(row=0, column=1, sticky="nsew")
        right.columnconfigure(0, weight=1)
        right.rowconfigure(2, weight=1)
        metric_box = ttk.LabelFrame(right, text="2. Compare by", padding=6)
        metric_box.grid(row=0, column=0, sticky="ew")
        self.metric_var = tk.StringVar(value=next(iter(SIMILARITY_METRICS)))
        for label in SIMILARITY_METRICS:
            ttk.Radiobutton(metric_box, text=label, value=label,
                            variable=self.metric_var).grid(sticky="w")

        run_row = ttk.Frame(right)
        run_row.grid(row=1, column=0, sticky="ew", pady=8)
        button = ttk.Button(run_row, text="Find 10 most similar players", command=self._run_similar)
        button.grid(row=0, column=0)
        self._analysis_buttons.append(button)
        self.selected_player_var = tk.StringVar(value="Selected player: none")
        ttk.Label(run_row, textvariable=self.selected_player_var).grid(row=0, column=1, padx=10)

        columns = {"rank": ("Rank", 50), "player": ("Player", 240), "distance": ("Distance", 110),
                   "games_played": ("Games", 70)}
        frame, self.similar_tree = _table(right, columns)
        frame.grid(row=2, column=0, sticky="nsew")
        self.similar_caption_var = tk.StringVar()
        ttk.Label(right, textvariable=self.similar_caption_var, wraplength=520).grid(
            row=3, column=0, sticky="w", pady=(4, 0))
        return tab

    # ------------------------------------------------------- background tasks

    def _start_task(self, description: str, work: Callable[[ProgressReporter], Any],
                    on_done: Callable[[Any], None],
                    on_progress: Optional[Callable[[Any], None]] = None) -> None:
        """Run ``work`` in the background, showing ``description`` meanwhile."""
        if self.tasks.busy:
            messagebox.showinfo(APP_TITLE, "Please wait for the current task to finish.",
                                parent=self.root)
            return

        def finished(result: Any) -> None:
            self._set_idle("Done.")
            on_done(result)

        def failed(exc: BaseException) -> None:
            self._set_idle("Ready.")
            self._show_error(exc)

        # Recover if the background thread cannot be started.
        try:
            self.tasks.start(work, finished, failed, on_progress)
        except Exception as exc:
            failed(exc)
            return
        self.status_var.set(description)
        self.busy_bar.grid()
        self.busy_bar.start(12)
        self.root.configure(cursor="watch")
        self._refresh_buttons()

    def _set_idle(self, message: str) -> None:
        self.busy_bar.stop()
        self.busy_bar.grid_remove()
        self.root.configure(cursor="")
        self.status_var.set(message)
        self._refresh_buttons()

    def _poll_tasks(self) -> None:
        """Deliver worker results and schedule the next poll while open."""
        self._poll_job = None
        if self._closing:
            return
        try:
            self.tasks.poll()
        finally:
            if not self._closing:
                self._poll_job = self.after(POLL_INTERVAL_MS, self._poll_tasks)

    def _refresh_buttons(self) -> None:
        """Disable buttons while busy, and analysis buttons until data is loaded."""
        idle = not self.tasks.busy
        for button in self._task_buttons:
            button.state(["!disabled"] if idle else ["disabled"])
        ready = idle and self.games is not None
        for button in self._analysis_buttons:
            button.state(["!disabled"] if ready else ["disabled"])

    def _show_error(self, exc: BaseException) -> None:
        """Report an error in a dialog; the application keeps running."""
        if isinstance(exc, ChessAppError):
            messagebox.showerror("Error", str(exc), parent=self.root)
        elif isinstance(exc, MemoryError):
            messagebox.showerror("Error", "Not enough memory to process this data file.",
                                 parent=self.root)
        else:  # a bug: keep the details on the console for the developers
            traceback.print_exception(type(exc), exc, exc.__traceback__, file=sys.stderr)
            messagebox.showerror("Unexpected error",
                                 f"Something went wrong: {type(exc).__name__}: {exc}",
                                 parent=self.root)

    # ------------------------------------------------------------ data file

    def _choose_data_file(self) -> None:
        path = filedialog.askopenfilename(parent=self.root, title="Open preprocessed data file",
                                          filetypes=DATA_FILE_TYPES)
        if path:
            self._load_data(path)

    def _load_data(self, path: str) -> None:
        def work(_report: ProgressReporter) -> tuple[pd.DataFrame, PlayerIndex]:
            games = load_games(path)
            return games, PlayerIndex(list_players(games))

        def done(result: tuple[pd.DataFrame, PlayerIndex]) -> None:
            self.games, self.players = result
            counts = self.games["time_control"].value_counts()
            per_tc = ", ".join(f"{counts.get(tc, 0):,} {tc}" for tc in TIME_CONTROLS)
            self.data_path_var.set(path)
            self.data_info_var.set(
                f"{len(self.games):,} games ({per_tc}); {len(self.players):,} players.")
            self.status_var.set(f"Loaded {Path(path).name}.")
            self._clear_results()
            self._update_player_list()
            self._refresh_buttons()

        self._start_task(f"Loading {Path(path).name}…", work, done)

    def _clear_results(self) -> None:
        """Forget results computed from a previously loaded file."""
        self._clear_chart()
        for tree in (self.improved_tree, self.similar_tree):
            tree.delete(*tree.get_children())
        self.improved_caption_var.set("")
        self.similar_caption_var.set("")
        self.player_search_var.set("")
        self.selected_player_var.set("Selected player: none")

    # ------------------------------------------------------------ 2.1

    def _choose_raw_file(self) -> None:
        path = filedialog.askopenfilename(parent=self.root, title="Choose raw lichess data",
                                          filetypes=RAW_FILE_TYPES)
        if path:
            self.raw_path_var.set(path)

    def _choose_output_file(self) -> None:
        path = filedialog.asksaveasfilename(
            parent=self.root, title="Save preprocessed data as", defaultextension=".csv",
            filetypes=[("CSV", "*.csv"), ("Compressed CSV", "*.csv.gz")])
        if path:
            self.out_path_var.set(path)

    def _run_preprocess(self) -> None:
        raw, out = self.raw_path_var.get(), self.out_path_var.get()
        if not raw or not out:
            self._show_error(InvalidValueError(
                "Choose both the raw lichess file and where to save the result."))
            return
        load_after = self.load_after_var.get()

        def work(report: ProgressReporter) -> PreprocessStats:
            return preprocess(raw, out, progress_callback=lambda read, kept: report((read, kept)))

        def progress(counts: tuple[int, int]) -> None:
            read, kept = counts
            self.preprocess_progress_var.set(f"{read:,} games read, {kept:,} kept…")

        def done(stats: PreprocessStats) -> None:
            self.preprocess_progress_var.set("Finished.")
            _set_text(self.preprocess_summary, f"{stats.summary()}\n\nSaved to {out}")
            if load_after:
                self._load_data(out)

        _set_text(self.preprocess_summary, "")
        self.preprocess_progress_var.set("Starting…")
        self._start_task(f"Preprocessing {Path(raw).name}…", work, done, progress)

    # ------------------------------------------------------------ 2.2

    def _run_openings(self) -> None:
        games = self._require_games()
        if games is None:
            return
        try:
            time_control = self.openings_tc.get()
            game_filter = GameFilter(
                None if time_control == ALL_TIME_CONTROLS else time_control,
                parse_rating(self.min_rating.get(), "minimum rating"),
                parse_rating(self.max_rating.get(), "maximum rating"),
            )
        except ChessAppError as exc:
            self._show_error(exc)
            return
        self._start_task("Counting openings…",
                         lambda _report: opening_popularity(games, game_filter),
                         self._show_openings)

    def _show_openings(self, result: OpeningPopularity) -> None:
        if result.games_selected == 0:
            messagebox.showinfo("Opening popularity",
                                f"No games match the selection ({result.game_filter.describe()}).",
                                parent=self.root)
            self._clear_chart()
            return
        if self.figure is None:  # matplotlib missing: the tab already says so
            return
        self.figure.clear()
        draw_popularity(self.figure.add_subplot(), result)
        self.canvas.draw_idle()
        self.status_var.set(f"{len(result.table)} openings in at least 1% of "
                            f"{result.games_selected:,} games.")

    def _clear_chart(self) -> None:
        if self.figure is None:
            return
        self.figure.clear()
        ax = self.figure.add_subplot()
        ax.axis("off")
        ax.text(0.5, 0.5, "Choose the filters above and click “Show chart”.",
                ha="center", va="center", color="gray")
        self.canvas.draw_idle()

    # ------------------------------------------------------------ 2.3

    def _run_improved(self) -> None:
        games = self._require_games()
        if games is None:
            return
        time_control = self.improved_tc.get()

        def done(table: pd.DataFrame) -> None:
            rows = [(rank, row.player, row.initial_rating, row.final_rating,
                     f"{row.improvement:+d}", row.games_played)
                    for rank, row in table[list(IMPROVEMENT_COLUMNS)].iterrows()]
            _fill_table(self.improved_tree, rows)
            self.improved_caption_var.set(
                f"Top {len(table)} most improved {time_control} players: post-game rating in "
                "their last game minus pre-game rating in their first game.")

        self._start_task(f"Finding the most improved {time_control} players…",
                         lambda _report: most_improved(games, time_control), done)

    # ------------------------------------------------------------ 2.4

    def _schedule_player_search(self) -> None:
        """Filter the player list shortly after the user stops typing."""
        if self._closing:
            return
        if self._search_job is not None:
            self.after_cancel(self._search_job)
        self._search_job = self.after(SEARCH_DELAY_MS, self._run_player_search)

    def _run_player_search(self) -> None:
        """Run the scheduled search and clear its timer reference."""
        self._search_job = None
        self._update_player_list()

    def _update_player_list(self) -> None:
        # An immediate refresh replaces any pending search.
        if self._search_job is not None:
            self.after_cancel(self._search_job)
            self._search_job = None
        selection = self.player_list.curselection()
        chosen = str(self.player_list.get(selection[0])) if selection else None
        self.player_list.delete(0, "end")
        if self.players is None:
            self.player_count_var.set("No data loaded.")
            return
        matches, total = self.players.search(self.player_search_var.get())
        self.player_list.insert("end", *matches)
        if chosen in matches:  # a refresh must not silently drop the user's choice
            self.player_list.selection_set(matches.index(chosen))
        else:
            self._on_player_selected()  # keep the "Selected player" label truthful
        if total == 0:
            self.player_count_var.set("No player matches the search.")
        elif total > len(matches):
            self.player_count_var.set(f"Showing {len(matches):,} of {total:,} matching players. "
                                      "Type more of the name to narrow the list.")
        else:
            self.player_count_var.set(f"{total:,} matching players.")

    def _on_player_selected(self) -> None:
        player = self._selected_player()
        self.selected_player_var.set(f"Selected player: {player or 'none'}")

    def _selected_player(self) -> Optional[str]:
        """The player chosen in the list, or the one exactly typed in the search box."""
        selection = self.player_list.curselection()
        if selection:
            return str(self.player_list.get(selection[0]))
        if self.players is not None:
            return self.players.lookup(self.player_search_var.get())
        return None

    def _run_similar(self) -> None:
        games = self._require_games()
        if games is None:
            return
        player = self._selected_player()
        if player is None:
            self._show_error(InvalidValueError(
                "Choose a player from the list first (type in the search box to find them)."))
            return
        metric_label = self.metric_var.get()
        metric = SIMILARITY_METRICS[metric_label]

        def done(table: pd.DataFrame) -> None:
            rows = [(rank, row.player, f"{row.distance:.2f}", row.games_played)
                    for rank, row in table.iterrows()]
            _fill_table(self.similar_tree, rows)
            if table.empty:
                caption = f"No other player can be compared with {player} by this metric."
            else:
                caption = metric.explanation.format(player=player)
            self.similar_caption_var.set(caption)

        self._start_task(f"Finding players similar to {player}…",
                         lambda _report: most_similar(games, player, metric.distances), done)

    # ------------------------------------------------------------ helpers

    def _require_games(self) -> Optional[pd.DataFrame]:
        if self.games is None:
            self._show_error(InvalidValueError("Open a preprocessed data file first."))
        return self.games

    def destroy(self) -> None:
        """Cancel pending callbacks before destroying the window's contents."""
        self._closing = True
        for job in (self._poll_job, self._search_job):
            if job is not None:
                self.after_cancel(job)
        self._poll_job = self._search_job = None
        self.busy_bar.stop()
        super().destroy()

    def confirm_close(self) -> None:
        """Window close button: warn if a task is still running."""
        if self.tasks.busy and not messagebox.askyesno(
                APP_TITLE, "A task is still running. Quit anyway?", parent=self.root):
            return
        self.root.destroy()


def _table(parent: tk.Misc, columns: dict[str, tuple[str, int]]) -> tuple[ttk.Frame, ttk.Treeview]:
    """A results table: ``(frame, tree)``, the Treeview and its scrollbar in a frame.

    ``columns`` maps column id -> (heading, width); the player column stretches.
    """
    frame = ttk.Frame(parent)
    frame.columnconfigure(0, weight=1)
    frame.rowconfigure(0, weight=1)
    tree = ttk.Treeview(frame, columns=tuple(columns), show="headings", height=10)
    for key, (heading, width) in columns.items():
        tree.heading(key, text=heading)
        tree.column(key, width=width, anchor="w" if key == "player" else "e",
                    stretch=key == "player")
    scroll = ttk.Scrollbar(frame, orient="vertical", command=tree.yview)
    tree.configure(yscrollcommand=scroll.set)
    tree.grid(row=0, column=0, sticky="nsew")
    scroll.grid(row=0, column=1, sticky="ns")
    return frame, tree


def _fill_table(tree: ttk.Treeview, rows: list[tuple]) -> None:
    tree.delete(*tree.get_children())
    for row in rows:
        tree.insert("", "end", values=row)


def _read_only_text(parent: tk.Misc, height: int) -> tk.Text:
    text = tk.Text(parent, height=height, wrap="word", state="disabled",
                   font="TkFixedFont", relief="flat", background="#f6f6f6")
    return text


def _set_text(widget: tk.Text, content: str) -> None:
    widget.configure(state="normal")
    widget.delete("1.0", "end")
    widget.insert("1.0", content)
    widget.configure(state="disabled")


def main() -> int:
    """Start the GUI; returns an exit code for ``cw2.py``."""
    try:
        root = tk.Tk()
    except tk.TclError as exc:  # e.g. no display available
        print(f"cw2.py: cannot start the GUI: {exc}", file=sys.stderr)
        return 1
    root.title(APP_TITLE)
    root.minsize(900, 600)
    if sys.platform.startswith("linux"):
        ttk.Style(root).theme_use("clam")
    app = ChessAnalyticsApp(root)

    def report_callback_exception(exc_type: type, exc: BaseException, tb: Any) -> None:
        app._show_error(exc)  # unexpected errors in event handlers: dialog, not a crash

    root.report_callback_exception = report_callback_exception  # type: ignore[method-assign]
    root.protocol("WM_DELETE_WINDOW", app.confirm_close)
    root.mainloop()
    return 0
