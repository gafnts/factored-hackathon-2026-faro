"""
The build writes the same bytes on every machine, from uv.lock's arm64 wheels and each zip's share of this package
(ADR-0004, Deployment; OPS-07).
"""

import hashlib
import importlib.util
import json
import marshal
import os
import re
import subprocess
import sys
import tomllib
import zipfile
from collections.abc import Sequence
from pathlib import Path

import pytest

from faro import build
from faro.contracts.gateway import tool_definitions

COMMIT = "0123456789abcdef0123456789abcdef01234567"


def tree(root: Path, files: dict[str, str]) -> Path:
    for name, text in files.items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
    return root


class Recorder:
    def __init__(self) -> None:
        self.commands: list[list[str]] = []

    def __call__(self, command: Sequence[str]) -> None:
        self.commands.append(list(command))


def test_a_zip_is_the_same_bytes_whenever_it_is_written(tmp_path: Path) -> None:
    source = tree(tmp_path / "src", {"b.py": "b", "a/c.py": "c"})
    build.write_zip(source, tmp_path / "one.zip")
    (source / "b.py").touch()
    build.write_zip(source, tmp_path / "two.zip")

    assert (tmp_path / "one.zip").read_bytes() == (tmp_path / "two.zip").read_bytes()
    with zipfile.ZipFile(tmp_path / "one.zip") as archive:
        infos = archive.infolist()
    assert [i.filename for i in infos] == ["a/c.py", "b.py"]
    assert {i.date_time for i in infos} == {build.EPOCH}
    assert {i.external_attr >> 16 for i in infos} == {0o644}


def test_what_the_install_adds_and_bytecode_stay_out(tmp_path: Path) -> None:
    source = tree(
        tmp_path / "src",
        {
            "bin/uvicorn": "#!/Users/someone/.venv/bin/python",
            ".lock": "",
            "pkg/__pycache__/m.cpython-313.pyc": "x",
            "pkg/m.py": "m",
            "pkg/bin/data.txt": "kept",
        },
    )
    build.write_zip(source, tmp_path / "out.zip")

    with zipfile.ZipFile(tmp_path / "out.zip") as archive:
        assert archive.namelist() == ["pkg/bin/data.txt", "pkg/m.py"]


def test_bytecode_is_the_same_bytes_from_any_checkout(tmp_path: Path) -> None:
    files = {"main.py": "import pkg.m\n", "pkg/m.py": "def f():\n    return 'm'\n"}
    zips = []
    for checkout in ("one", "another/deeper"):
        source = tree(tmp_path / checkout / "package", files)
        build.compile_code(source)
        build.write_zip(source, tmp_path / checkout / "out.zip", compiled=True)
        zips.append(tmp_path / checkout / "out.zip")

    assert zips[0].read_bytes() == zips[1].read_bytes()
    with zipfile.ZipFile(zips[0]) as archive:
        assert archive.namelist() == [
            "__pycache__/main.cpython-313.pyc",
            "main.py",
            "pkg/__pycache__/m.cpython-313.pyc",
            "pkg/m.py",
        ]


def test_bytecode_is_unchecked_and_carries_its_sources_hash(tmp_path: Path) -> None:
    # PEP 552's header: the magic number, the flags (1 is hash-based and unchecked), then the source's hash. The
    # Runtime loads an unchecked file without a look at the source beside it, so only the build can catch a stale one.
    source = tree(tmp_path / "package", {"pkg/m.py": "def f():\n    return 'm'\n"})
    build.compile_code(source)

    compiled = Path(importlib.util.cache_from_source(source / "pkg/m.py")).read_bytes()
    assert compiled[:4] == importlib.util.MAGIC_NUMBER
    assert int.from_bytes(compiled[4:8], "little") == 1
    assert compiled[8:16] == importlib.util.source_hash(
        (source / "pkg/m.py").read_bytes()
    )
    assert marshal.loads(compiled[16:]).co_filename == "pkg/m.py"


def test_bytecode_comes_only_from_the_pinned_python(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    recorder = Recorder()
    monkeypatch.setattr("platform.python_version", lambda: "3.13.0")

    with pytest.raises(SystemExit, match=r"3\.13\.0, and mise\.toml pins"):
        build.compile_code(tmp_path, recorder)

    assert not recorder.commands


def test_a_record_lists_only_what_its_zip_holds(tmp_path: Path) -> None:
    source = tree(
        tmp_path / "src",
        {
            "bin/uvicorn": "#!/Users/someone/.venv/bin/python",
            "uvicorn/main.py": "m",
            "uvicorn-1.0.dist-info/RECORD": (
                "bin/uvicorn,sha256=machine,35\n"
                '"uvicorn/main.py",sha256=m,1\n'
                "uvicorn-1.0.dist-info/RECORD,,\n"
            ),
        },
    )
    build.write_zip(source, tmp_path / "out.zip")

    with zipfile.ZipFile(tmp_path / "out.zip") as archive:
        assert archive.read("uvicorn-1.0.dist-info/RECORD").decode() == (
            '"uvicorn/main.py",sha256=m,1\nuvicorn-1.0.dist-info/RECORD,,\n'
        )


def test_the_runtime_gets_its_groups_wheels_its_share_and_an_entry_script(
    tmp_path: Path,
) -> None:
    recorder = Recorder()

    target = build.build_artifact(build.RUNTIME, tmp_path, COMMIT, recorder)

    export, install, compiled = recorder.commands
    assert export[:2] == ["uv", "export"]
    assert export[export.index("--only-group") + 1] == "agent"
    assert "--no-emit-project" in export
    assert install[:3] == ["uv", "pip", "install"]
    assert list(build.PLATFORM) == install[4 : 4 + len(build.PLATFORM)]
    # A bare interpreter, since the bytes follow what the compiling process has imported.
    assert compiled[:5] == [sys.executable, "-I", "-S", "-m", "compileall"]
    assert compiled[-1] == str(tmp_path / "runtime" / "package")
    with zipfile.ZipFile(target) as archive:
        names = archive.namelist()
        assert archive.read("main.py").decode() == (
            f"from faro.agent.app import main\n\nmain('{COMMIT}')\n"
        )
    assert {name.split("/")[0] for name in names} == {"faro", "main.py"}
    assert {name.split("/")[1] for name in names if name.startswith("faro/")} == {
        "__init__.py",
        *build.RUNTIME.code,
    }
    assert "faro/agent/prompts/reply.md" in names
    assert "faro/contracts/execution-record.schema.json" in names
    assert not [name for name in names if name.startswith("faro/contracts/examples/")]


def test_the_trigger_gets_its_groups_sdk_and_its_share_alone(tmp_path: Path) -> None:
    # It reads the staff allowlist, so it carries the SDK its group locks rather than the runtime's own.
    recorder = Recorder()
    pre_token = next(a for a in build.ARTIFACTS if a.name == "pre_token")

    target = build.build_artifact(pre_token, tmp_path, COMMIT, recorder)

    export, install = recorder.commands
    assert export[export.index("--only-group") + 1] == "identity"
    assert install[:3] == ["uv", "pip", "install"]
    with zipfile.ZipFile(target) as archive:
        assert archive.namelist() == [
            "faro/__init__.py",
            "faro/identity/__init__.py",
            "faro/identity/pre_token.py",
        ]


@pytest.mark.parametrize("artifact", build.ARTIFACTS, ids=lambda a: a.name)
def test_each_share_imports_on_its_own(
    artifact: build.Artifact, tmp_path: Path
) -> None:
    # The deployed code imports at the top of its modules, so importing each module finds every module it needs.
    build.copy_code(artifact, tmp_path)
    modules = [
        ".".join(path.relative_to(tmp_path).with_suffix("").parts).removesuffix(
            ".__init__"
        )
        for path in sorted(tmp_path.rglob("*.py"))
    ]
    # A fresh interpreter, with the share ahead of the editable install of the whole package.
    script = (
        "import importlib, sys\n"
        "sys.path.insert(0, sys.argv[1])\n"
        "for module in sys.argv[2:]:\n"
        "    importlib.import_module(module)\n"
    )
    done = subprocess.run(
        [sys.executable, "-I", "-c", script, str(tmp_path), *modules],
        capture_output=True,
        text=True,
    )

    assert done.returncode == 0, done.stderr


def test_the_committed_gateway_tools_are_the_contracts_reduced_copy() -> None:
    assert build.GATEWAY_TOOLS.read_text(encoding="utf-8") == build.gateway_tools(), (
        "infra/modules/gateway/tools.json is stale; run make build"
    )
    assert json.loads(build.gateway_tools()) == tool_definitions()


def test_main_builds_every_artifact_and_rewrites_the_gateway_tools(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    out, tools = tmp_path / "build", tmp_path / "tools.json"
    built = build.main(out, tools, Recorder(), COMMIT)

    assert [p.name for p in built] == [f"{a.name}.zip" for a in build.ARTIFACTS]
    sums = (out / "SHA256SUMS").read_text(encoding="utf-8").splitlines()
    assert sums == [
        f"{hashlib.sha256(p.read_bytes()).hexdigest()}  {p.name}" for p in built
    ]
    assert tools.read_text(encoding="utf-8") == build.gateway_tools()
    assert "build/runtime.zip" in capsys.readouterr().out


def test_a_version_bump_changes_no_zip(tmp_path: Path) -> None:
    # The version names a release and reaches no artifact (ADR-0009): only an installed project carries it, in its
    # wheel's metadata, so the stand-in install refuses one.
    def run_in(project: Path) -> build.Run:
        def run(command: Sequence[str]) -> None:
            if list(command[:2]) == ["uv", "export"]:
                subprocess.run(command, check=True, cwd=project)
                return
            if command[0] != "uv":
                build.run(command)
                return
            requirements = Path(command[list(command).index("-r") + 1])
            listed = requirements.read_text(encoding="utf-8")
            assert not re.search(r"^(-e\s|\.|file:)", listed, re.MULTILINE)
            target = Path(command[list(command).index("--target") + 1])
            (target / "requirements.txt").write_text(listed, encoding="utf-8")

        return run

    version = tomllib.loads((build.ROOT / "pyproject.toml").read_text())["project"][
        "version"
    ]
    bumped = tmp_path / "bumped"
    bumped.mkdir()
    for name, line in (
        ("pyproject.toml", 'version = "{}"'),
        ("uv.lock", 'name = "faro"\nversion = "{}"'),
    ):
        text = (build.ROOT / name).read_text(encoding="utf-8")
        assert text.count(line.format(version)) == 1
        (bumped / name).write_text(
            text.replace(line.format(version), line.format("99.0.0")), encoding="utf-8"
        )

    zips = [
        build.main(tmp_path / at, tmp_path / f"{at}.json", run_in(project), COMMIT)
        for at, project in (("before", build.ROOT), ("after", bumped))
    ]

    before, after = ([path.read_bytes() for path in built] for built in zips)
    assert before == after
    with zipfile.ZipFile(zips[0][0]) as runtime:
        assert "langgraph" in runtime.read("requirements.txt").decode()


@pytest.mark.parametrize("dirty", ["", " M src/faro/agent/app.py"])
def test_the_runtime_is_stamped_with_the_last_commit_of_its_code(
    dirty: str, capsys: pytest.CaptureFixture[str]
) -> None:
    asked: list[list[str]] = []

    def git(args: Sequence[str]) -> str:
        asked.append(list(args))
        return COMMIT if args[0] == "log" else dirty

    assert build.app_version(git) == COMMIT
    assert asked[0] == [
        "log",
        "-1",
        "--format=%H",
        "--",
        *build.pathspecs(build.RUNTIME),
    ]
    assert ("uncommitted" in capsys.readouterr().err) == bool(dirty)


def test_the_stamp_names_a_commit_of_this_repository() -> None:
    assert re.fullmatch("[0-9a-f]{40}", build.app_version())


def test_only_a_commit_to_the_runtimes_share_moves_the_stamp(tmp_path: Path) -> None:
    # A git hook exports GIT_DIR and its kin, which would point these commands at the repository running the tests.
    alone = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}

    def git(args: Sequence[str]) -> str:
        done = subprocess.run(
            ["git", *args],
            check=True,
            cwd=tmp_path,
            capture_output=True,
            text=True,
            env=alone,
        )
        return done.stdout.strip()

    def commit(files: dict[str, str]) -> None:
        tree(tmp_path, files)
        git(["add", "."])
        git(
            ["-c", "user.name=t", "-c", "user.email=t@example.com"]
            + ["-c", "commit.gpgsign=false", "commit", "--quiet", "-m", "c"]
        )

    git(["init", "--quiet"])
    commit({"src/faro/agent/app.py": "a"})
    stamped = build.app_version(git)
    for elsewhere in (
        {"src/faro/evaluation/oracle.py": "o"},
        {"src/faro/console/case.py": "c"},
        {"src/faro/contracts/examples/chat.json": "{}"},
        {"pyproject.toml": "dev tools", "uv.lock": "dev tools", "README.md": "docs"},
    ):
        commit(elsewhere)
        assert build.app_version(git) == stamped
    commit({"src/faro/tools/cards.py": "t"})

    assert build.app_version(git) != stamped
