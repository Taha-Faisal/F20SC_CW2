"""Exception hierarchy for the chess analytics application.

Every error that should be reported to the user (rather than shown as a
traceback) derives from :class:`ChessAppError`.  The CLI catches this base
class, prints the message and exits; the GUI can catch it and show the
message in a dialog while letting the user carry on.
"""


class ChessAppError(Exception):
    """Base class for all user-facing application errors."""


class DataFileError(ChessAppError):
    """A data file is missing, unreadable, or contains malformed data."""


class InvalidValueError(ChessAppError, ValueError):
    """A user-supplied value (player name, time control, rating...) is invalid.

    Also a ``ValueError``, so code that catches the built-in exception for a
    bad value keeps working (see docs/ARCHITECTURE_2.3.md, section 7.3).
    """
