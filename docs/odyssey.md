# Odyssey roadmap

Odyssey shows the highest state that current evidence supports for each region and delivery milestone in [the registry](ascension/registry.json).

```sh
python -B odyssey.py roadmap
python -B odyssey.py roadmap --region Metron
python -B odyssey.py roadmap --html > roadmap.html
python -B odyssey.py init --repo PATH --objective "TEXT" --mode Labs
```

Each item claims one state. `state` is the result after these checks, and `recheck` lists the files behind a downgrade.

| Claimed state | Evidence it needs |
| --- | --- |
| Proposed | None |
| Experimental, Implemented | Every file in `paths` is readable, inside the repository and not reached through a link. Each path is plain, such as `docs/odyssey.md`, and matches the name on disk exactly, including case |
| Independently verified | `review` names the reviewer and the Git blob of every file they reviewed |
| Integrated | A current review, committed files and a description in `integration` |
| Released | Everything above, and the exact name of a commit tag in `release` that contains the same files |
| Blocked, Regressed, Superseded | A `reason` |

A changed file invalidates its review, even after a commit. Blank or malformed review, integration or release evidence lowers only that item. A missing or blank `reason`, or a path list of the wrong type, stops the command with an error that names the item.

`unmet_requirements` lists requirements that are not Implemented, Independently verified, Integrated or Released. It does not change the item's own state, so an item can be Released while something it requires is not ready. `uncommitted` lists files that differ from `HEAD`, including untracked files. `baseline_drift` lists evidence files that have changed since the registry's baseline.

These checks compare files and required fields. They do not judge whether a review or integration was good. The states describe the files an item lists, and `acceptance` describes its next check. Odyssey ignores inherited `GIT_*` variables. It does not read GitHub, T3 or CI.
