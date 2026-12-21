"""Read a complete Python definition without sending an entire module to an agent."""
import argparse
import ast
import hashlib
from pathlib import Path
import sys


def focus(path, symbol, budget=6000):
    raw = path.read_bytes()
    text = raw.decode("utf-8-sig").replace("\r\n", "\n").replace("\r", "\n")
    scope = ast.parse(text, filename=str(path))
    for name in symbol.split("."):
        matches = [node for node in scope.body
                   if isinstance(node, (ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef))
                   and node.name == name]
        if len(matches) != 1:
            raise ValueError(f"{name}: expected one direct definition, found {len(matches)}")
        scope = matches[0]
    start = min([scope.lineno] + [d.lineno for d in scope.decorator_list])
    end = scope.end_lineno
    body = "\n".join(text.split("\n")[start-1:end]) + "\n"
    digest = hashlib.sha256(raw).hexdigest()
    packet = f"{path}:{start}-{end} sha256={digest}\n{body}"
    if len(packet) > budget:
        raise ValueError(f"Needs {len(packet)} characters. Select a method or increase --chars.")
    return packet


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("file", type=Path)
    parser.add_argument("symbol", help="Direct function, class or Class.method")
    parser.add_argument("--chars", type=int, default=6000)
    args = parser.parse_args()
    try:
        sys.stdout.buffer.write(focus(args.file, args.symbol, args.chars).encode())
    except (SyntaxError, ValueError, OSError) as error:
        parser.error(str(error))
