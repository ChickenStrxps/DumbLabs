import os, sys, subprocess, json, tempfile, pathlib, tiktoken

codec = tiktoken.get_encoding("o200k_base")
with tempfile.TemporaryDirectory() as d:
    root = pathlib.Path(d)
    env = dict(os.environ, DARVIS_BRAIN=str(root / "brain"))
    for k in ("DARVIS_QUIET", "DARVIS_INSTANCE"):
        env.pop(k, None)

    def run(*args, data=None):
        r = subprocess.run(
            [sys.executable, "-B", "cortex.py", "--db", str(root / "db"), *args],
            input=json.dumps(data).encode(),
            env=env,
            capture_output=True,
            check=True,
        )
        print(
            args[0],
            len(codec.encode_ordinary(r.stdout.decode())),
            len(codec.encode_ordinary(r.stderr.decode())),
            r.stderr.decode()[:18],
        )
        return json.loads(r.stdout)

    file = root / "praxis.py"
    file.write_bytes(subprocess.check_output(["git", "show", "4bce733:praxis.py"]))
    run(
        "save",
        "--source",
        file,
        data=dict(
            project="DumbLabs",
            claim="Praxis uses a unique temporary file for writes",
            status="observed",
            evidence=["praxis.py NamedTemporaryFile"],
        ),
    )
    normal = run("find", "praxis", "writes")
    checked = run("find", "praxis", "writes", "--source", file)
    assert normal["hits"] == checked["hits"] and len(normal["hits"]) == 1
    file.write_bytes(subprocess.check_output(["git", "show", "2b10cf7:praxis.py"]))
    assert run("find", "praxis", "writes", "--source", file)["hits"] == []
