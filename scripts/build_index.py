#!/usr/bin/env python3
"""Build The Book Ledger's offline ISBN lookup file from Open Library data dumps.

Usage (the dumps are streamed, never stored):
    gzip -dc ol_dump_authors_latest.txt.gz  | python3 build_index.py authors authors.tsv
    gzip -dc ol_dump_editions_latest.txt.gz | python3 build_index.py editions authors.tsv books.db stats.json
    gzip -dc ol_dump_works_latest.txt.gz    | python3 build_index.py works authors.tsv books.db stats.json

Many editions don't list their author or subjects themselves; Open Library keeps those on
the "work" (the book in general). The works pass fills those gaps, then drops the helper column.

Each dump line is: type <TAB> key <TAB> revision <TAB> last_modified <TAB> JSON record.

Output: a SQLite database with one row per ISBN-13:
    books(isbn INTEGER PRIMARY KEY, title, authors, publisher, year, pages, subjects, lang, cover)
"""
import json
import re
import sqlite3
import sys
import time

YEAR = re.compile(r"\b(1[4-9]\d\d|20\d\d)\b")


def isbn10_to_13(s):
    core = "978" + s[:9]
    total = sum(int(c) * (3 if i % 2 else 1) for i, c in enumerate(core))
    return core + str((10 - total % 10) % 10)


def valid13(s):
    if len(s) != 13 or not s.isdigit() or not s.startswith(("978", "979")):
        return False
    total = sum(int(c) * (3 if i % 2 else 1) for i, c in enumerate(s[:12]))
    return (10 - total % 10) % 10 == int(s[12])


def valid10(s):
    if len(s) != 10 or not s[:9].isdigit() or not (s[9].isdigit() or s[9] == "X"):
        return False
    total = sum((10 if c == "X" else int(c)) * (10 - i) for i, c in enumerate(s))
    return total % 11 == 0


def clean_isbn(raw):
    s = re.sub(r"[^0-9Xx]", "", str(raw)).upper()
    if len(s) == 10 and valid10(s):
        return isbn10_to_13(s)
    if len(s) == 13 and valid13(s):
        return s
    return None


def work_id(key):
    # "/works/OL45883W" -> 45883
    m = re.match(r"/works/OL(\d+)W$", key or "")
    return int(m.group(1)) if m else None


def author_id(key):
    # "/authors/OL12345A" -> 12345 (integers keep the lookup table small in memory)
    m = re.match(r"/authors/OL(\d+)A$", key or "")
    return int(m.group(1)) if m else None


def build_authors(out_path):
    n = 0
    with open(out_path, "w", encoding="utf-8") as out:
        for line in sys.stdin:
            parts = line.rstrip("\n").split("\t", 4)
            if len(parts) < 5 or parts[0] != "/type/author":
                continue
            aid = author_id(parts[1])
            if aid is None:
                continue
            try:
                name = json.loads(parts[4]).get("name", "")
            except ValueError:
                continue
            name = " ".join(str(name).split())
            if name:
                out.write(f"{aid}\t{name}\n")
                n += 1
    print(f"authors written: {n:,}", file=sys.stderr)


def load_authors(path):
    names = {}
    with open(path, encoding="utf-8") as f:
        for line in f:
            aid, _, name = line.rstrip("\n").partition("\t")
            names[int(aid)] = name
    return names


def text(v, limit=300):
    return " ".join(str(v).split())[:limit] if v else None


def build_editions(authors_path, db_path, stats_path):
    t0 = time.time()
    names = load_authors(authors_path)
    print(f"authors loaded: {len(names):,} in {time.time() - t0:.0f}s", file=sys.stderr)

    db = sqlite3.connect(db_path)
    db.executescript(
        """
        PRAGMA journal_mode = OFF; PRAGMA synchronous = OFF; PRAGMA page_size = 4096;
        CREATE TABLE books(
            isbn INTEGER PRIMARY KEY,   -- ISBN-13 as a number
            title TEXT, authors TEXT, publisher TEXT, year INTEGER,
            pages INTEGER, subjects TEXT, lang TEXT, cover INTEGER,
            work INTEGER                -- helper for the works pass; dropped afterwards
        ) WITHOUT ROWID;
        """
    )
    sql = "INSERT OR IGNORE INTO books VALUES (?,?,?,?,?,?,?,?,?,?)"
    stats = {"editions": 0, "with_isbn": 0, "rows_offered": 0, "bad_json": 0,
             "prefix_9780_9781": 0, "langs": {}}
    batch = []
    for line in sys.stdin:
        parts = line.rstrip("\n").split("\t", 4)
        if len(parts) < 5 or parts[0] != "/type/edition":
            continue
        stats["editions"] += 1
        try:
            r = json.loads(parts[4])
        except ValueError:
            stats["bad_json"] += 1
            continue
        isbns = {i for i in (clean_isbn(x) for x in (r.get("isbn_13") or []) + (r.get("isbn_10") or [])) if i}
        if not isbns:
            continue
        stats["with_isbn"] += 1

        title = text(" : ".join(x for x in (r.get("title"), r.get("subtitle")) if x).replace(" : ", ": ", 1))
        authors = [names.get(author_id(a.get("key"))) for a in (r.get("authors") or []) if isinstance(a, dict)]
        authors = ", ".join(a for a in authors if a) or text(r.get("by_statement"), 120)
        pubs = r.get("publishers") or []
        publisher = text(pubs[0], 120) if pubs else None
        m = YEAR.search(str(r.get("publish_date") or ""))
        year = int(m.group(1)) if m else None
        try:
            pages = int(r.get("number_of_pages")) if r.get("number_of_pages") else None
        except (TypeError, ValueError):
            pages = None
        subjects = [s for s in (r.get("subjects") or []) if isinstance(s, str)][:3]
        langs = r.get("languages") or []
        lang = langs[0].get("key", "").rsplit("/", 1)[-1] if langs and isinstance(langs[0], dict) else None
        covers = [c for c in (r.get("covers") or []) if isinstance(c, int) and c > 0]
        works = [work_id(w.get("key")) for w in (r.get("works") or []) if isinstance(w, dict)]
        work = next((w for w in works if w), None)
        stats["langs"][lang or "?"] = stats["langs"].get(lang or "?", 0) + 1

        for isbn in isbns:
            if isbn.startswith(("9780", "9781")):
                stats["prefix_9780_9781"] += 1
            batch.append((int(isbn), title, authors or None, publisher, year, pages,
                          "; ".join(subjects) or None, lang, covers[0] if covers else None, work))
        if len(batch) >= 50000:
            db.executemany(sql, batch)
            stats["rows_offered"] += len(batch)
            batch = []
            if stats["editions"] % 2_000_000 < 50000:
                print(f"  {stats['editions']:,} editions read, {time.time() - t0:.0f}s", file=sys.stderr)
    if batch:
        db.executemany(sql, batch)
        stats["rows_offered"] += len(batch)
    db.commit()
    stats["rows"] = db.execute("SELECT COUNT(*) FROM books").fetchone()[0]
    stats["rows_english_prefix"] = db.execute(
        "SELECT COUNT(*) FROM books WHERE isbn BETWEEN 9780000000000 AND 9781999999999").fetchone()[0]
    db.close()
    stats["langs"] = dict(sorted(stats["langs"].items(), key=lambda kv: -kv[1])[:15])
    stats["seconds"] = round(time.time() - t0)
    with open(stats_path, "w") as f:
        json.dump(stats, f, indent=2)
    print(json.dumps(stats, indent=2), file=sys.stderr)


def fill_from_works(authors_path, db_path, stats_path):
    """Fill missing authors and subjects from the works dump."""
    t0 = time.time()
    db = sqlite3.connect(db_path)
    db.executescript("PRAGMA journal_mode = OFF; PRAGMA synchronous = OFF;")
    needed = {w for (w,) in db.execute(
        "SELECT DISTINCT work FROM books WHERE work IS NOT NULL AND (authors IS NULL OR subjects IS NULL)")}
    print(f"works needed: {len(needed):,}", file=sys.stderr)
    names = load_authors(authors_path)
    db.execute("CREATE TABLE works(id INTEGER PRIMARY KEY, authors TEXT, subjects TEXT) WITHOUT ROWID")
    batch, seen = [], 0
    for line in sys.stdin:
        parts = line.rstrip("\n").split("\t", 4)
        if len(parts) < 5 or parts[0] != "/type/work":
            continue
        wid = work_id(parts[1])
        if wid not in needed:
            continue
        try:
            r = json.loads(parts[4])
        except ValueError:
            continue
        seen += 1
        ids = []
        for a in r.get("authors") or []:
            if isinstance(a, dict):
                inner = a.get("author")
                key = inner.get("key") if isinstance(inner, dict) else a.get("key")
                ids.append(author_id(key))
        authors = ", ".join(n for n in (names.get(i) for i in ids) if n) or None
        subjects = "; ".join([s for s in (r.get("subjects") or []) if isinstance(s, str)][:3]) or None
        if authors or subjects:
            batch.append((wid, authors, subjects))
        if len(batch) >= 50000:
            db.executemany("INSERT OR IGNORE INTO works VALUES (?,?,?)", batch)
            batch = []
    if batch:
        db.executemany("INSERT OR IGNORE INTO works VALUES (?,?,?)", batch)
    del names, needed
    before = db.execute("SELECT SUM(authors IS NULL), SUM(subjects IS NULL) FROM books").fetchone()
    db.execute("""UPDATE books SET
                    authors  = COALESCE(authors,  (SELECT w.authors  FROM works w WHERE w.id = books.work)),
                    subjects = COALESCE(subjects, (SELECT w.subjects FROM works w WHERE w.id = books.work))
                  WHERE work IS NOT NULL AND (authors IS NULL OR subjects IS NULL)""")
    after = db.execute("SELECT SUM(authors IS NULL), SUM(subjects IS NULL) FROM books").fetchone()
    db.execute("DROP TABLE works")
    db.execute("ALTER TABLE books DROP COLUMN work")
    db.commit()
    db.close()
    stats = json.load(open(stats_path))
    stats.update({"works_matched": seen, "authors_missing_before": before[0], "authors_missing_after": after[0],
                  "subjects_missing_before": before[1], "subjects_missing_after": after[1],
                  "works_seconds": round(time.time() - t0)})
    json.dump(stats, open(stats_path, "w"), indent=2)
    print(json.dumps(stats, indent=2), file=sys.stderr)


if __name__ == "__main__":
    if sys.argv[1] == "authors":
        build_authors(sys.argv[2])
    elif sys.argv[1] == "editions":
        build_editions(sys.argv[2], sys.argv[3], sys.argv[4])
    elif sys.argv[1] == "works":
        fill_from_works(sys.argv[2], sys.argv[3], sys.argv[4])
    else:
        sys.exit("usage: build_index.py authors OUT | editions AUTHORS DB STATS | works AUTHORS DB STATS")
