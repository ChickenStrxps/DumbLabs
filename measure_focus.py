"""Reproduce the README comparison. Requires tiktoken with o200k_base."""

import pathlib
import subprocess
import sys
import tempfile

import tiktoken

codec = tiktoken.get_encoding("o200k_base")
for file, name, start, end in [
    ("cortex.py", "search", 148, 160),
    ("synapse.py", "claim", 119, 138),
    ("pulse.py", "plan", 290, 323),
]:
    source = pathlib.Path(file).read_bytes().decode().replace("\r\n", "\n")
    expected = "".join(source.splitlines(True)[start - 1 : end])
    assert expected.startswith("def " + name + "(")
    with tempfile.TemporaryDirectory() as folder:
        (pathlib.Path(folder) / file).write_bytes(source.encode())
        result = (
            subprocess.check_output(
                [sys.executable, "-B", str(pathlib.Path("focus.py").resolve()), file, name], cwd=folder
            )
            .decode()
            .replace("\r\n", "\n")
        )
    assert result.split("\n", 1)[1] == expected
    full, focused = [len(codec.encode_ordinary(s)) for s in (source, result)]
    assert focused < full
    print(
        file, name, full, len(codec.encode_ordinary(expected)), focused, round(100 * (1 - focused / full), 1)
    )
