"""
mise installs the pnpm that packageManager pins, so the pnpm that runs is the one mise.lock checked, and the validate
hook initializes Terraform in every root and in no other folder, so each provider it runs is one a lock names
(ADR-0008; OPS-07).
"""

import json
import re
import subprocess
import tomllib
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]


def test_mise_installs_the_pnpm_package_manager_pins() -> None:
    tools = tomllib.loads((ROOT / "mise.toml").read_text())["tools"]
    package = json.loads((ROOT / "web" / "package.json").read_text())
    assert package["packageManager"] == f"pnpm@{tools['pnpm']}"


def test_the_validate_hook_runs_in_every_root_and_in_no_other_folder() -> None:
    """A root is a folder with a committed lock file. The hook's pattern names them, so a new root has to join it."""
    repos = yaml.safe_load((ROOT / ".pre-commit-config.yaml").read_text())["repos"]
    [validate] = [
        hook
        for repo in repos
        for hook in repo["hooks"]
        if hook["id"] == "terraform_validate"
    ]
    files = re.compile(validate["files"])
    listed = subprocess.run(
        ["git", "ls-files", "infra"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=True,
    )
    tracked = listed.stdout.splitlines()
    roots = {
        Path(path).parent
        for path in tracked
        if Path(path).name == ".terraform.lock.hcl"
    }
    assert {Path(path).parent for path in tracked if files.search(path)} == roots
