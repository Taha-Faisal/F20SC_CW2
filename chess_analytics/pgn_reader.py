"""Streaming reader for PGN files, plain or Zstandard compressed.

Only the *header* section of each game is of interest to this application,
so instead of parsing the moves with python-chess we read the file line by
line and collect the ``[Tag "Value"]`` lines of every game.  This keeps
memory use constant (one game at a time) and is far faster than a full
parse, which matters for month-sized lichess dumps.

Lines are read as bytes and only tag lines are decoded to text.  Move text
lines (with clock and eval comments) make up most of the data, so skipping
their UTF-8 decoding makes preprocessing several times faster.

Public interface
----------------
open_pgn(path)        -> context manager yielding a binary line stream.
iter_game_headers(f)  -> iterator of ``dict[str, str]``, one per game.
"""

from __future__ import annotations

import io
from contextlib import contextmanager
from pathlib import Path
from typing import BinaryIO, Iterable, Iterator, Optional

from .errors import DataFileError

#: First four bytes of every Zstandard frame.
ZSTD_MAGIC = b"\x28\xb5\x2f\xfd"


def parse_tag_line(line: str) -> tuple[str, str] | None:
    """Split a tag pair line such as ``[White "Magnus"]`` into (name, value).

    Plain string operations are used instead of a regular expression, as
    this runs for every header line and is the hot path of preprocessing.

    Returns:
        ``(name, value)``, or ``None`` if the line is not a valid tag pair.
    """
    line = line.rstrip()
    space = line.find(' "')
    if space < 2 or not line.endswith('"]'):
        return None
    name = line[1:space]
    if not name.isidentifier():
        return None
    return name, _unescape(line[space + 2:-2])


def _zstd_reader(binary: io.BufferedReader) -> io.RawIOBase:
    """Wrap a binary file in a streaming Zstandard decompressor.

    Uses the standard library ``compression.zstd`` (Python 3.14+) when
    available and falls back to the third-party ``zstandard`` package.
    """
    try:
        from compression import zstd  # type: ignore[import-not-found]
        return zstd.ZstdFile(binary, mode="rb")
    except ImportError:
        pass
    try:
        import zstandard
    except ImportError as exc:
        raise DataFileError(
            "This file is Zstandard compressed, but no Zstandard library is "
            "available. Use Python 3.14+ or run: pip install zstandard"
        ) from exc
    return zstandard.ZstdDecompressor().stream_reader(binary, read_across_frames=True)


@contextmanager
def open_pgn(path: str | Path) -> Iterator[BinaryIO]:
    """Open ``path`` for reading lines of bytes, decompressing it if needed.

    Compression is detected from the file's magic bytes rather than its
    extension, so a renamed file still works.

    Raises:
        DataFileError: if the file does not exist or cannot be read.
    """
    path = Path(path)
    if not path.exists():
        raise DataFileError(f"File not found: {path}")
    if not path.is_file():
        raise DataFileError(f"Not a regular file: {path}")
    try:
        binary = open(path, "rb")
    except OSError as exc:
        raise DataFileError(f"Cannot open {path}: {exc.strerror or exc}") from exc

    try:
        try:
            magic = binary.peek(4)[:4]
        except OSError as exc:
            raise DataFileError(f"Cannot read {path}: {exc}") from exc
        if not magic:
            raise DataFileError(f"Raw data file is empty: {path}")
        if magic in (b"PK\x03\x04", b"PK\x05\x06", b"PK\x07\x08"):
            raise DataFileError(f"{path} is a ZIP archive; extract the PGN file first.")
        if magic == ZSTD_MAGIC:
            with io.BufferedReader(_zstd_reader(binary), buffer_size=1 << 20) as stream:
                yield stream
        else:
            yield binary
    finally:
        binary.close()


def _unescape(value: str) -> str:
    """Undo PGN string escaping (``\\"`` and ``\\\\``)."""
    return value.replace('\\"', '"').replace("\\\\", "\\") if "\\" in value else value


def iter_game_headers(
    stream: BinaryIO, wanted_tags: Optional[Iterable[str]] = None
) -> Iterator[dict[str, str]]:
    """Yield the header tags of each game in a binary PGN stream.

    A new game starts at the first tag line that follows move text (or the
    start of the file).  Tag lines are decoded as UTF-8 (invalid bytes are
    replaced, so one bad byte cannot abort a long run).  Tag lines that do
    not match the PGN syntax are ignored; games are still yielded so the
    caller can decide whether the headers it needs are present.

    Args:
        stream: binary stream from :func:`open_pgn`.
        wanted_tags: if given, only these tags are decoded and returned,
            which noticeably speeds up large files.

    Raises:
        DataFileError: if the stream cannot be decoded or decompressed.
    """
    wanted = None if wanted_tags is None else {tag.encode() for tag in wanted_tags}
    headers: dict[str, str] = {}
    in_headers = False  # inside a game's header block
    started = False     # at least one tag line seen for the current game
    try:
        for line in stream:
            if line.startswith(b"["):
                if not in_headers:
                    # Only a valid tag can start a new game.
                    if parse_tag_line(line.decode("utf-8", errors="replace")) is None:
                        continue
                    if started:
                        yield headers
                    headers, in_headers, started = {}, True, True
                if wanted is not None and line[1:line.find(b" ")] not in wanted:
                    continue
                tag = parse_tag_line(line.decode("utf-8", errors="replace"))
                if tag:
                    headers[tag[0]] = tag[1]
            elif in_headers and line.strip():
                in_headers = False
    except Exception as exc:  # zstd/IO errors surface here mid-stream
        if isinstance(exc, DataFileError):
            raise
        raise DataFileError(f"Error while reading data: {exc}") from exc
    if started:
        yield headers
