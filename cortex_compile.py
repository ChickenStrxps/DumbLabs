"""Compile local Cortex searches. Input is UTF-8 JSONL, one query string per line."""
import argparse
from collections import Counter, defaultdict
from contextlib import closing
from functools import lru_cache
import json
import os
from pathlib import Path
import sqlite3
import tempfile
from zipfile import ZipFile, ZIP_DEFLATED, is_zipfile

import cortex


def compile_archive(db, source, output):
    if os.path.lexists(output):
        raise FileExistsError(output)
    postings = defaultdict(list)
    catalog = []
    for handle, brief, saved, tokens in cortex.documents(db):
        index = len(catalog)
        catalog.append(dict(handle=handle, **brief))
        for token in tokens:
            postings[token].append((index, saved, handle))

    @lru_cache(maxsize=8192)
    def rank(query):
        wanted = cortex.words(query) - cortex.FILLER
        if not wanted:
            raise ValueError("query contains only filler")
        scores = Counter(row for term in wanted for row in postings.get(term, ()))
        needed = min(2, len(wanted))
        ranked = sorted(((-score, -saved, handle, idx) for (idx, saved, handle), score
                         in scores.items() if score >= needed))
        return json.dumps([row[3] for row in ranked[:10]]).encode() + b"\n"

    # Publish only a complete archive and never replace an existing one.
    count = 0
    with tempfile.TemporaryDirectory(dir=output.parent) as folder:
        staged = Path(folder) / "batch.zip"
        with ZipFile(staged, "w", ZIP_DEFLATED, compresslevel=1) as archive:
            rows = Path(folder) / "results.jsonl"
            archive.writestr("catalog.json", json.dumps(catalog))
            with archive.open("queries.jsonl", "w", force_zip64=True) as queries, rows.open("wb") as results:
                for count, line in enumerate(source, 1):
                    query = json.loads(line.decode("utf-8"))
                    if not isinstance(query, str):
                        raise ValueError(f"expected query string at line {count}")
                    results.write(rank(query))
                    queries.write(line)
            archive.write(rows, "results.jsonl")
        os.link(staged, output)
    return dict(searches=count, rankings=rank.cache_info().misses, bytes=output.stat().st_size)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("queries", type=Path)
    parser.add_argument("archive", type=Path)
    parser.add_argument("--db", type=Path, default=cortex.DEFAULT_DB)
    args = parser.parse_args()
    with closing(sqlite3.connect(args.db.resolve().as_uri() + "?mode=ro", uri=True)) as db:
        if is_zipfile(args.queries):
            with ZipFile(args.queries) as previous, previous.open("queries.jsonl") as source:
                print(json.dumps(compile_archive(db, source, args.archive)))
            return
        with args.queries.open("rb") as source:
            print(json.dumps(compile_archive(db, source, args.archive)))


if __name__ == "__main__":
    main()
