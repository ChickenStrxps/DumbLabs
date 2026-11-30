# Kosmos

Run `python kosmos.py .` after a commit to classify the immutable Git tree. Use
`--records resources.json` for additional resources such as threads and tasks.
Each record needs a unique string id and kind. Optional depends lists resource
IDs. Equal supplied digests group potential duplicates. Review these suggestions
before acting. Kosmos preserves every original and never moves a file.

With `--db DB` Kosmos also indexes Cortex findings and saves the catalog through
Synapse content-addressed storage. Repeated events for the same input reuse the
handle. An earlier handle retrieves the previous organization. Unknown files
retain a generic classification. No model route has qualified for ambiguity.

The benchmark and evidence classifiers use path conventions. They do not certify
the truth of a claim. Cross-repository dependency extraction and automatic event
subscriptions remain future objectives.

Pass --project NAME --prefer ID KIND with --db to record an explicit grouping
decision in Cortex. Later catalogs for that project use the preference and
cite its handle. Supply --previous HANDLE to compare resource additions,
removals and changes. Compare snapshots from the same repository and scope.
Run on a commit event or an explicit refresh; there is no polling process.

An independent synthetic check found 11 errors in 20 cases at 530db33 and zero at 4bc61b5. See the [Evolution trial](classification-trial.json) for the incident and two final holdouts. Production accuracy remains unknown.
