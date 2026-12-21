"""A second session must not receive a stale claim after a local edit."""

import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


class SourceRecall(unittest.TestCase):
    def test_recall_across_processes(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source = root / "example.py"
            source.write_bytes(b"x = 1")

            def run(*args, data=None):
                return json.loads(
                    subprocess.check_output(
                        [
                            sys.executable,
                            "-B",
                            str(Path(__file__).resolve().parents[1] / "cortex.py"),
                            "--db",
                            str(root / "memory.sqlite"),
                            *args,
                        ],
                        input=json.dumps(data).encode(),
                        env=dict(os.environ, DARVIS_BRAIN="off"),
                    )
                )

            finding = dict(
                project="demo", claim="example value is one", status="observed", evidence=["line 1"]
            )
            run("save", "--source", str(source), data=finding)
            query = ("find", "example", "value", "--source", str(source))
            self.assertEqual(run(*query)["hits"][0]["claim"], finding["claim"])
            source.write_bytes(b"x = 2")
            self.assertFalse(run(*query)["hits"])
            self.assertEqual(run(*query)["excluded"], 1)
            self.assertEqual(len(run("find", "example", "value")["hits"]), 1)
            run("save", data=dict(finding, claim="example value unverified"))
            source.write_bytes(b"x = 1")
            self.assertEqual(run(*query, "--limit", "1")["hits"][0]["claim"], finding["claim"])
