"""Write the activity database from a verified DumbLabs Actions run to stdout."""

import argparse
import hashlib
import io
import json
import os
import subprocess
import sys
import zipfile
import zlib

REPOSITORY = "ChickenStrxps/DumbLabs"
WORKFLOW = ".github/workflows/darvis-activity.yml"
MAX_BYTES = 8 * 1024 * 1024


def gh(endpoint):
    result = subprocess.run(
        ["gh", "api", "--hostname", "github.com", endpoint],
        stdin=subprocess.DEVNULL, capture_output=True, timeout=15,
        env={**os.environ, "GH_PROMPT_DISABLED": "1"},
    )
    if result.returncode:
        raise ValueError("GitHub rejected the request. Check the run ID and gh authentication.")
    return result.stdout


def database(run_id, request=gh):
    repo = f"repos/{REPOSITORY}/actions"
    run_path = f"{repo}/runs/{run_id}"
    run = json.loads(request(run_path))
    if (
        run["id"] != run_id or run["path"] != WORKFLOW
        or run["head_repository"]["id"] != run["repository"]["id"]
        or run["repository"]["full_name"].casefold() != REPOSITORY.casefold()
        or run["status"] != "completed" or run["conclusion"] != "success"
    ):
        raise ValueError("Run is not a successful DARVIS activity workflow in DumbLabs.")

    attempt = run["run_attempt"]
    if type(attempt) is not int or attempt <= 0:
        raise ValueError("Invalid workflow attempt.")
    name = f"darvis-brain-{attempt}"
    listing = json.loads(request(f"{run_path}/artifacts?name={name}"))
    artifacts = listing["artifacts"]
    if listing["total_count"] != 1 or len(artifacts) != 1:
        raise ValueError("The workflow attempt must have one activity artifact.")
    artifact, = artifacts
    if (
        artifact["name"] != name or artifact["expired"]
        or not 0 < artifact["size_in_bytes"] <= MAX_BYTES
        or artifact["workflow_run"]["id"] != run_id
        or artifact["workflow_run"]["repository_id"] != run["repository"]["id"]
        or artifact["workflow_run"]["head_repository_id"] != run["head_repository"]["id"]
        or artifact["workflow_run"]["head_sha"] != run["head_sha"]
    ):
        raise ValueError("Activity artifact is expired, too large, or from another run.")

    artifact_id = artifact["id"]
    if type(artifact_id) is not int or artifact_id <= 0:
        raise ValueError("Invalid artifact ID.")
    archive = request(f"{repo}/artifacts/{artifact_id}/zip")
    digest = "sha256:" + hashlib.sha256(archive).hexdigest()
    if len(archive) != artifact["size_in_bytes"] or digest != artifact.get("digest"):
        raise ValueError("Activity archive does not match GitHub's digest and size.")

    with zipfile.ZipFile(io.BytesIO(archive)) as zipped:
        entries = zipped.infolist()
        if len(entries) != 1 or entries[0].filename != "brain.sqlite" or not 0 < entries[0].file_size <= MAX_BYTES:
            raise ValueError("Activity archive must contain one small brain.sqlite file.")
        return zipped.read(entries[0])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run", type=int, help="GitHub Actions run ID")
    args = parser.parse_args()
    if args.run <= 0:
        parser.error("run ID must be positive")
    try:
        sys.stdout.buffer.write(database(args.run))
    # A bad response can also be null, too deeply nested, encrypted, damaged or compressed in an unknown way.
    except (OSError, subprocess.TimeoutExpired, ValueError, LookupError, TypeError, AttributeError, RuntimeError,
            EOFError, zipfile.BadZipFile, zlib.error) as error:
        sys.exit(f"GitHub activity import failed. {error}")


if __name__ == "__main__":
    main()
