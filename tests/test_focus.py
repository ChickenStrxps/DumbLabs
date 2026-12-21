import hashlib
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from focus import focus


class FocusTest(unittest.TestCase):
    def test_method(self):
        with TemporaryDirectory() as folder:
            path = Path(folder) / "example.py"
            path.write_bytes(b"class A:\r\n    @staticmethod\r\n    async def run():\r\n        return 7\r\nother = 8")
            result = focus(path, "A.run")
            self.assertEqual(result, f"{path}:2-4 sha256={hashlib.sha256(path.read_bytes()).hexdigest()}\n"
                             "    @staticmethod\n    async def run():\n        return 7\n")
            with self.assertRaises(ValueError):
                focus(path, "A.run", len(result)-1)
            path.write_text("def run(): pass\ndef run(): pass")
            for name in ("run", "missing"):
                with self.assertRaises(ValueError):
                    focus(path, name)

    def test_multiline_decorator(self):
        with TemporaryDirectory() as folder:
            path = Path(folder) / "decorators.py"
            for decorators in ("@(\n    wrap\n)\n", "@outer\n@(first\n @ second)\n"):
                source = decorators + "def go(): pass\n"
                path.write_text("unrelated = 4\n" + source)
                self.assertEqual(focus(path, "go").split("\n", 1)[1], source)
