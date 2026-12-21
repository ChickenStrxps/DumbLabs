# Aisthesis campaign observations

A local operator can subscribe a named consumer to selected future state changes in a Sisyphus campaign. The subscription installs a SQLite trigger in that campaign database. A successful campaign update and its pending event commit together. The consumer publishes a content-addressed Synapse observation, appends its handle to the consumer’s feed, and acknowledges the input in one transaction. Another local process can read the resulting feed incrementally.

Run these commands against a disposable Labs campaign database. Replace `DB` with its path and `CAMPAIGN` with the handle from `campaign.py prepare`. The consumer name in this example is `roadmap`.

```sh
python -B aisthesis.py --db DB grant roadmap CAMPAIGN start.running checkpoint.paused
# Use the ordinary campaign preview and approval flow to start and checkpoint the campaign.
python -B aisthesis.py --db DB consume roadmap --limit 32
python -B aisthesis.py --db DB feed roadmap
python -B aisthesis.py --db DB feed roadmap --after 1
python -B aisthesis.py --db DB revoke roadmap CAMPAIGN
```

Use the final `cursor` returned by a page for the next read. Pages contain up to 128 rows. A repeated grant adds event kinds. Revocation discards pending work for the named campaign and consumer and preserves their acknowledged feed history. Subscribing again starts with future head changes. Each feed reference expands to `aisthesis.observation/v1` through the existing evidence store.

The effect covered by crash recovery is publication to this SQLite feed. A caller controls when its worker drains the queue. Delivery latency includes that interval. The consumer label is a local selector. Filesystem access to the entire database remains the trust boundary. Queue depth can grow while a consumer is offline. This source covers campaign state transitions. Until the first `grant` creates its tables, `consume`, `feed` and `revoke` stop with a `no such table` error. Initial preparation, feedback branches, cross-machine delivery and external side effects remain outside the experiment.

## Reproduce the failure and recovery

From a Git checkout of DumbLabs, run:

```sh
python -B -m unittest discover -s tests -p test_aisthesis.py -v
```

The test prepares campaigns against the checked-out repository’s committed `campaign.py`, opens a new SQLite database, and publishes real state changes with campaign approvals. A subprocess exits after inserting the observation and before deleting the pending event. Two new processes race to consume the recovered queue. The test also redelivers a previously acknowledged envelope, rolls back a producer transaction, skips an unsubscribed source and an unselected event kind, removes a grant that has a queued event, and revokes a grant with pending work. It checks the feed’s exact event IDs, order, uniqueness and evidence hashes.

## Local cost

On Windows with Python 3.14.3, the median campaign apply call took 6.827 ms without a subscription and 6.948 ms with one (84 calls per condition). A cold worker took a median 126.712 ms to drain 21 events across four launches. These observations include SQLite I/O and, for the worker, interpreter startup. A recovery test was running concurrently on the same machine. The figures describe this development checkout and do not establish a performance gain. The trigger requires no resident observer. CPU utilization and idle power were unmeasured.

To repeat the timing, run this Python from the repository root. Units are milliseconds.

```python
import json, sqlite3, statistics, subprocess, sys, tempfile, time
from pathlib import Path
import aisthesis, campaign
samples = {False: [], True: []}
cold = []
with tempfile.TemporaryDirectory() as folder:
    for index, subscribed in enumerate([False, True, True, False] * 2):
        path = Path(folder) / f"{index}.db"
        db = sqlite3.connect(path)
        campaign.initialize(db)
        cid = campaign.prepare(db, ".", "DumbLabs", "python", "campaign.py", ["apply"])
        if subscribed:
            aisthesis.grant(db, "roadmap", cid, ["start.running", "checkpoint.paused", "resume.running"])
        for action in ["start"] + ["checkpoint", "resume"] * 10:
            approval = campaign.preview(db, cid, action, "test")["approval"]
            start = time.perf_counter_ns()
            campaign.apply(db, cid, action, "test", approval)
            samples[subscribed].append((time.perf_counter_ns()-start)/1e6)
        db.close()
        if subscribed:
            start = time.perf_counter_ns()
            result = subprocess.check_output([sys.executable, "-B", "aisthesis.py", "--db", path,
                                              "consume", "roadmap"])
            cold.append((time.perf_counter_ns()-start)/1e6)
            assert len(json.loads(result)["observations"]) == 21
for label, series in [("control", samples[False]), ("subscribed", samples[True]), ("cold_drain", cold)]:
    print(label, len(series), round(statistics.median(series), 3), "ms")
```
