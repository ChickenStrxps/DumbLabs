"""Run explicitly against a local Cortex snapshot: python -B tests/bench_compile.py."""
import hashlib
import json
from pathlib import Path
import sqlite3
import sys
import tempfile
import time
from zipfile import ZipFile

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import cortex
from cortex_compile import compile_archive


def main():
    with tempfile.TemporaryDirectory() as folder, sqlite3.connect(
        cortex.DEFAULT_DB.as_uri() + "?mode=ro", uri=True
    ) as db:
        db.execute("BEGIN")
        terms = ("cortex search", "zzmissing", "model trial")
        prefix = "darvisbenchcase"
        assert all(not token.startswith(prefix) for *_, tokens in cortex.documents(db) for token in tokens)
        source = Path(folder) / "input"
        archive = Path(folder) / "archive.zip"
        with source.open("wb") as stream:
            for i in range(1_000_000):
                stream.write(f' "{terms[i % 3]} {prefix}{i}" \r\n'.encode())
        expected = [cortex.search(db, q + " " + prefix + "0") for q in terms]
        with source.open("rb") as stream:
            start = time.perf_counter()
            stats = compile_archive(db, stream, archive)
            elapsed = time.perf_counter() - start
        with ZipFile(archive) as batch:
            assert batch.testzip() is None
            assert hashlib.sha256(batch.read("queries.jsonl")).digest() == hashlib.sha256(source.read_bytes()).digest()
            catalog = json.loads(batch.read("catalog.json"))
            with batch.open("results.jsonl") as results:
                for i, line in enumerate(results):
                    assert [catalog[j] for j in json.loads(line)] == expected[i % 3]
                assert i == 999999
        print(stats, "seconds", round(elapsed, 3), "query bytes", source.stat().st_size,
              "hits per pattern", list(map(len, expected)))


if __name__ == "__main__":
    main()
