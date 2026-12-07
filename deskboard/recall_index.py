"""The recall index: session text kept in SQLite so a search does not reread every log.

Recall (deskboard.recall) works without this module; the index only makes it
fast. It is a cache of the logs and nothing else: every search first brings it
in line with the log files (by modification time and size), and a missing,
corrupt or outdated file is thrown away and built again. The search itself still
decides what matches, in Python, from the passages the index hands back, so the
indexed and the unindexed search cannot disagree.

The file holds private session text. It lives in the support folder only, and
only its owner can read it.
"""

import functools
import os
import sqlite3

from deskboard import paths

FILE_NAME = "recall-index.sqlite3"
# Raise this when the tables or what goes into them change: an index with another
# number is rebuilt.
VERSION = 1
# How long to wait for another process that is writing the index before searching without it.
BUSY_SECONDS = 2.0
# Logs indexed per transaction, so an interrupted first build keeps most of its work.
BATCH = 100
# A passage's rowid is its file's id and its place in the file, so one file's
# passages are a rowid range.
SHIFT = 32

# The trigram tokenizer is what makes this a substring search like the unindexed
# one ("budget" finds "budgets"), in any script. Case folding is done in Python
# and stored in ``low``, so SQLite and Python cannot fold differently.
# detail=none keeps the index small; GLOB does not need positions.
SCHEMA = (
    """
BEGIN;
CREATE TABLE files (
    id INTEGER PRIMARY KEY,
    path TEXT UNIQUE NOT NULL,
    mtime REAL NOT NULL,
    size INTEGER NOT NULL,
    offset INTEGER NOT NULL,
    passages INTEGER NOT NULL,
    title TEXT
);
CREATE VIRTUAL TABLE passages USING fts5(
    low, text UNINDEXED, ts UNINDEXED, speaker UNINDEXED, cwd UNINDEXED,
    tokenize = 'trigram case_sensitive 1', detail = none
);
PRAGMA user_version = %d;
COMMIT;
"""
    % VERSION
)


def index_path():
    return os.path.join(paths.support_dir(), FILE_NAME)


@functools.lru_cache(maxsize=None)
def available():
    """Whether this Python's SQLite has FTS5 with the trigram tokenizer (SQLite 3.34)."""
    try:
        conn = sqlite3.connect(":memory:")
        try:
            conn.execute(
                "CREATE VIRTUAL TABLE probe USING fts5("
                "low, tokenize = 'trigram case_sensitive 1', detail = none)"
            )
        finally:
            conn.close()
    except sqlite3.Error:
        return False
    return True


def forget(path=None):
    """Delete the index. The next indexed search builds it again."""
    path = path or index_path()
    for suffix in ("", "-journal", "-wal", "-shm"):
        try:
            os.remove(path + suffix)
        except OSError:
            pass


def connect(path):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    # Created here, not by SQLite, so the file is never readable by anyone else.
    # SQLite gives its journal the same permissions as the database.
    os.close(os.open(path, os.O_RDWR | os.O_CREAT, 0o600))
    os.chmod(path, 0o600)
    conn = sqlite3.connect(path, timeout=BUSY_SECONDS, isolation_level=None)
    try:
        if conn.execute("PRAGMA user_version").fetchone()[0] != VERSION:
            if conn.execute("SELECT count(*) FROM sqlite_master").fetchone()[0]:
                raise sqlite3.DatabaseError("the recall index has another layout")
            conn.executescript(SCHEMA)
    except BaseException:
        conn.close()
        raise
    return conn


def drop_passages(conn, file_id):
    conn.execute(
        "DELETE FROM passages WHERE rowid >= ? AND rowid < ?",
        (file_id << SHIFT, (file_id + 1) << SHIFT),
    )


def sync_file(conn, path, mtime, size, read):
    """Bring one log's rows up to date. Returns whether anything had to be read."""
    row = conn.execute(
        "SELECT id, mtime, size, offset, passages, title FROM files WHERE path = ?", (path,)
    ).fetchone()
    if row and row[1] == mtime and row[2] == size:
        return False
    file_id, start, count, title = (row[0], row[3], row[4], row[5]) if row else (None, 0, 0, None)
    # Logs are appended to, so a log that grew is read from where the last read
    # stopped. ``read`` refuses when that place is no longer the start of a line.
    got = read(path, start) if 0 < start <= size else None
    if got is None:
        if row:
            drop_passages(conn, file_id)
        start, count, title = 0, 0, None
        got = read(path, 0)
    if got is None:
        # Unreadable right now: leave it out, and try again on the next search.
        if row:
            conn.execute("DELETE FROM files WHERE id = ?", (file_id,))
        return True
    new_title, passages, end = got
    title = new_title or title
    values = (mtime, size, end, count + len(passages), title)
    if row:
        conn.execute(
            "UPDATE files SET mtime = ?, size = ?, offset = ?, passages = ?, title = ? WHERE id = ?",
            values + (file_id,),
        )
    else:
        file_id = conn.execute(
            "INSERT INTO files (mtime, size, offset, passages, title, path) VALUES (?, ?, ?, ?, ?, ?)",
            values + (path,),
        ).lastrowid
    conn.executemany(
        "INSERT INTO passages (rowid, low, text, ts, speaker, cwd) VALUES (?, ?, ?, ?, ?, ?)",
        (
            ((file_id << SHIFT) + count + i, text.lower(), text, ts, speaker, cwd)
            for i, (ts, speaker, cwd, text) in enumerate(passages)
        ),
    )
    return True


def sync(conn, files, read):
    """Make the index hold exactly ``files``: (path, mtime, size) of each log to search."""
    wanted = {path for path, _, _ in files}
    conn.execute("BEGIN IMMEDIATE")
    for file_id, path in conn.execute("SELECT id, path FROM files").fetchall():
        if path not in wanted:
            drop_passages(conn, file_id)
            conn.execute("DELETE FROM files WHERE id = ?", (file_id,))
    changed = 0
    for path, mtime, size in files:
        if sync_file(conn, path, mtime, size, read):
            changed += 1
            if changed % BATCH == 0:
                conn.execute("COMMIT")
                conn.execute("BEGIN IMMEDIATE")
    conn.execute("COMMIT")


def candidates(conn, terms, files):
    """(path, title, passages) of each log in which every term appears, in the order of ``files``.

    Only the passages that contain a term are returned; nothing else counts
    towards a match. None when a term cannot be looked up.
    """
    file_ids, rows = None, {}
    for term in terms:
        if any(c in term for c in "*?["):
            # GLOB would read these as wildcards. Recall's own terms never hold one.
            return None
        # The trigram index answers this for a term of three characters or more;
        # a shorter one makes SQLite read every passage, which is still far less
        # than reading the logs.
        found = conn.execute(
            "SELECT rowid, ts, speaker, cwd, text FROM passages WHERE low GLOB ?",
            ("*%s*" % term,),
        ).fetchall()
        in_files = {row[0] >> SHIFT for row in found}
        file_ids = in_files if file_ids is None else file_ids & in_files
        if not file_ids:
            return []
        rows.update((row[0], row[1:]) for row in found)
    by_file = {}
    for rowid in sorted(rows):
        if rowid >> SHIFT in file_ids:
            by_file.setdefault(rowid >> SHIFT, []).append(rows[rowid])
    order = {path: i for i, (path, _, _) in enumerate(files)}
    out = []
    for file_id, passages in by_file.items():
        path, title = conn.execute(
            "SELECT path, title FROM files WHERE id = ?", (file_id,)
        ).fetchone()
        out.append((path, title, passages))
    out.sort(key=lambda found: order.get(found[0], len(order)))
    return out


def passages_with(conn, terms, need):
    """(path, title, passages) of each log with a passage that holds ``need`` or more of ``terms``.

    Only those passages are returned. This is the narrowing step for "last
    touched" (deskboard.last_touched), which judges them itself. None when a
    term cannot be looked up.
    """
    counts = {}
    for term in terms:
        if any(c in term for c in "*?["):
            return None
        # Row ids only: a common word is in many passages, and their text is not needed yet.
        for (rowid,) in conn.execute(
            "SELECT rowid FROM passages WHERE low GLOB ?", ("*%s*" % term,)
        ):
            counts[rowid] = counts.get(rowid, 0) + 1
    by_file = {}
    for rowid in sorted(r for r, n in counts.items() if n >= need):
        by_file.setdefault(rowid >> SHIFT, []).append(rowid)
    out = []
    for file_id, rowids in by_file.items():
        passages = []
        # In pieces, to stay under SQLite's limit on the number of parameters.
        for i in range(0, len(rowids), 500):
            piece = rowids[i : i + 500]
            passages.extend(
                conn.execute(
                    "SELECT ts, speaker, cwd, text FROM passages WHERE rowid IN (%s) ORDER BY rowid"
                    % ",".join("?" * len(piece)),
                    piece,
                ).fetchall()
            )
        path, title = conn.execute(
            "SELECT path, title FROM files WHERE id = ?", (file_id,)
        ).fetchone()
        out.append((path, title, passages))
    return out


def ask(files, read, question, path=None):
    """``question(conn)`` answered from an index brought in line with ``files``, or None.

    ``read(path, start)`` returns (title, passages, end) for the log from byte
    ``start`` on, or None; see deskboard.recall.read_log. None comes back when
    SQLite has no FTS5, when another process is writing the index, or when the
    support folder cannot be written: the caller then does without the index.
    """
    if not available():
        return None
    path = path or index_path()
    # Twice: an index that cannot be read is deleted and built again.
    for _ in range(2):
        conn = None
        try:
            conn = connect(path)
            sync(conn, files, read)
            return question(conn)
        except sqlite3.Error as exc:
            if getattr(exc, "sqlite_errorcode", None) in (
                sqlite3.SQLITE_BUSY,
                sqlite3.SQLITE_LOCKED,
            ):
                return None
        except OSError:
            return None
        finally:
            if conn is not None:
                conn.close()
        forget(path)
    return None


def sessions(files, terms, read, path=None):
    """The logs among ``files`` that may match ``terms``, or None to search without the index."""
    return ask(files, read, lambda conn: candidates(conn, terms, files), path)
