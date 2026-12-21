# Homeostasis local hash budgets

Use one local SQLite file to limit the number of input bytes that cooperating campaign workers can pass to SHA-256. Each request reserves its maximum against the campaign, its project and the whole ledger in a single SQLite write transaction. A request that exceeds any ceiling fails before hashing. Configure the ledger once per accounting period and share its path across workers.

From the DumbLabs checkout, choose a new database path and run the following commands. The result identifies the selected file, the maximum prefix length, the measured bytes and their SHA-256 digest. The digest covers at most the requested prefix. Input is the file as read during execution.

```sh
python -B homeostasis.py --db budget.sqlite configure DumbLabs docs 32768 16384 8192
python -B homeostasis.py --db budget.sqlite reserve DumbLabs docs check-1 docs/architecture.md 8192
python -B homeostasis.py --db budget.sqlite run check-1
python -B homeostasis.py --db budget.sqlite status check-1
python -B homeostasis.py --db budget.sqlite balance DumbLabs docs
```

To cancel before execution, run `python -B homeostasis.py --db budget.sqlite cancel check-1`. Cancellation releases the full reservation. Replaying the same request ID and parameters returns its existing record. A changed request requires a new ID. Replaying a finished run returns the receipt without reopening the input. A read failure records the bytes hashed before failure. The unused allowance returns to all three scopes.

A worker commits the running state before opening the file. If it disappears before recording a receipt, the full reservation stays charged, the measured field stays null and retries leave the request alone. This can strand allowance until the accounting period ends. Keep the same ledger for the entire period. Creating another database starts independent accounting. Local processes with direct write access to the database are trusted. Project and campaign names are case-sensitive, so `P` and `p` have separate limits. Use the same spelling everywhere. The whole-ledger limit covers both.

The unit is input bytes passed to this hashing provider. Disk traffic, elapsed time, storage, external tools, token counts and currency require their own measurement boundaries. The receipt reports unknown currency cost as null. Existing Sisyphus runs do not automatically use this provider. Hosted release and cross-machine enforcement remain open.

## Reproduce the failure cases

```sh
python -B -m unittest discover -s tests -p test_homeostasis.py -v
```

The suite launches competing processes in different projects for the final five ecosystem bytes, checks an independently calculated prefix digest, and exercises project and campaign limits. It covers changed and duplicate request IDs, cancellation, short input, a missing file, a read that fails partway, and abrupt process death immediately after hashing. All five tests passed on the development machine. The crash left ten bytes reserved with unknown measured spend. An unchanged request could not spend them again.

In one local run, 30 reserve-and-run pairs each hashed the 4,126-byte architecture document at source revision `f974d08` (file SHA-256 `b5c8ddef2f1d5052f29dd8d0b26bac66ba6e855b82849eba989d7437e89a55ec`). Each digest matched a separate whole-file SHA-256, and all three available balances reached zero. Using one open SQLite connection on Windows, the first pair took 19.94 ms, the median was 19.38 ms and the sum was 586.11 ms. These observations include database transactions and exclude process startup. They establish the cost of this local case. Independent qualification and release remain pending.
