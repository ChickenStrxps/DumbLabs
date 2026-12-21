"""Bounded exact-token line lookup portfolio. Local functions never execute source."""
from collections import defaultdict
from hashlib import sha256
from pathlib import Path
import re
import time

import synapse

WORDS = re.compile(rb"[A-Za-z_][A-Za-z_0-9]*")
STRATEGIES = ("scan", "cache", "index")
MAX_BYTES = 131072
MAX_QUERIES = 64
ENGINE = sha256(Path(__file__).read_bytes().replace(b"\r\n", b"\n")).hexdigest()


def load_blob(repo, oid):
    if not re.fullmatch(r"[a-f0-9]{40}|[a-f0-9]{64}", oid):
        raise ValueError("Expected an immutable blob")
    if int(synapse.git(repo, "cat-file", "-s", oid)) > MAX_BYTES:
        raise ValueError("Source exceeds the workload byte limit")
    return synapse.git(repo, "cat-file", "blob", oid)


def workload(repo, path, queries, ref="HEAD"):
    if not 1 <= len(queries) <= MAX_QUERIES or any(
            not isinstance(q, str) or not q.isascii() or len(q) > 64 or not WORDS.fullmatch(q.encode())
            for q in queries):
        raise ValueError("Expected 1 to 64 ASCII identifier queries")
    query = synapse.request(repo, ref, path, queries[0])
    entry = synapse.git(repo, "--literal-pathspecs", "ls-tree", "-z", query["tree"], "--", path)
    meta, _, actual = entry.partition(b"\t")
    if actual != path.encode() + b"\0" or meta.split()[:2] not in (
            [b"100644", b"blob"], [b"100755", b"blob"]):
        raise ValueError("Expected a regular committed source file")
    oid = meta.split()[2].decode()
    source = load_blob(repo, oid)
    # Acceptance uses identifier boundaries independently of candidate tokenization.
    patterns = {q: re.compile(rb"(?<![A-Za-z_0-9])" + q.encode() + rb"(?![A-Za-z_0-9])")
                for q in set(queries)}
    # A digit prefix is not a valid identifier start; the portfolio deliberately
    # treats each maximal ASCII word (including digit-led words) as one unit.
    lines = source.splitlines()
    expected = {q: [i for i, line in enumerate(lines, 1) if rx.search(line)] for q, rx in patterns.items()}
    return dict(contract="sisyphus.lookup/v1", tree=query["tree"], path=path, blob=oid,
                queries=queries, bytes=len(source), expected=synapse.digest([expected[q] for q in queries]),
                engine=ENGINE)


def evaluate(source, queries, strategy):
    if strategy not in STRATEGIES or len(source) > MAX_BYTES or not 1 <= len(queries) <= MAX_QUERIES:
        raise ValueError("Unsupported or oversized evaluation")
    start = time.perf_counter_ns()
    lines = source.splitlines()
    # Count document scans, distinct token postings and map probes separately.
    scans = postings = probes = 0
    postings_by_word = defaultdict(list)
    cache = {}
    tokens = re.compile(rb"[A-Za-z_0-9]+").findall
    if strategy == "index":
        for i, line in enumerate(lines, 1):
            for word in set(tokens(line)):
                postings_by_word[word].append(i)
                postings += 1
    answers = []
    for name in queries:
        word = name.encode("ascii")
        if strategy == "index":
            probes += 1
            matches = postings_by_word.get(word, [])
        elif strategy == "cache" and word in cache:
            probes += 1
            matches = cache[word]
        else:
            matches = [i for i, line in enumerate(lines, 1) if word in tokens(line)]
            scans += len(lines)
            if strategy == "cache":
                cache[word] = matches
                probes += 1
        answers.append(matches)
    elapsed = time.perf_counter_ns() - start
    return dict(answer=synapse.digest(answers), cost=elapsed,
                operations=dict(line_scans=scans, posting_insertions=postings, map_probes=probes))
