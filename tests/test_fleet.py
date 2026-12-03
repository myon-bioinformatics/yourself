"""Fleet contracts through the parent's shared checks (vendor/fleet_check.py): locks, pins, benchmark, Node entry."""
import importlib.util
import sys
from pathlib import Path
import unittest
import json
import os

import pytest


def load_vendored(name, relpath):
    """Load a vendored file by path under a repo-unique name (cli_args README: Loading a vendored copy)."""
    if name not in sys.modules:
        spec = importlib.util.spec_from_file_location(name, Path(__file__).resolve().parents[1] / relpath)
        module = importlib.util.module_from_spec(spec)
        sys.modules[name] = module
        spec.loader.exec_module(module)
    return sys.modules[name]


fleet = load_vendored("yourself_fleet_check", "vendor/fleet_check.py")

ROOT = fleet.repo_root(__file__)
PARENT_WORKFLOW_PIN = "main"  # 🔁 own sources follow main (2026-11-28)
PYTHON_PARITY_PIN = "88260920e95c9f4a27f98c165a67969b0a67a810"
# Node sources and the shared checks stay on accepted upstream commits with exact bytes.
ACCEPTED = {
    "vendor/xprobe.py",
    "vendor/py_launch.cjs",
    "vendor/fleet_check.py",
    "vendor/cli_args.py",
    "vendor/cli_args-LICENSE",
}  # 🔁 locked destinations; they follow main
TOOL, ENV_VAR = "yourself.py", "YOURSELF_PYTHON"
CASES = {
    "help": (["--help"], 0),
    "bogus": (["--bogus"], 2),
    "minimal-json": (["--directory", "no-such-dir", "--minimal", "--no-network", "--no-probes", "--format", "json"], 0),
}
needs_node = pytest.mark.skipif(fleet.node() is None, reason="Node 26+ not available (set NODE)")


def test_vendor_lock_matches_checked_in_bytes_and_accepted_commits():
    fleet.check_lock(ROOT, sources={
        "vendor/py_launch.cjs": (fleet.PARENT, "py_launch.cjs"),
        "vendor/fleet_check.py": (fleet.PARENT, "fleet_check.py"),
        "vendor/myon-bioinformatics-LICENSE": (fleet.PARENT, "LICENSE"),
        "vendor/cli_args.py": ("myon-bioinformatics/cli_args", "cli_args.py"),
        "vendor/cli_args-LICENSE": ("myon-bioinformatics/cli_args", "LICENSE"),
    })


def test_parent_workflow_references_use_reviewed_rollout_commit():
    refs = fleet.parent_refs(ROOT)
    assert set(refs) == {PARENT_WORKFLOW_PIN, PYTHON_PARITY_PIN}
    assert refs.count(PYTHON_PARITY_PIN) == 1
    job = fleet.workflow_job(ROOT, "python-result-parity")
    assert f"uses: {fleet.PARENT}/.github/actions/compare-python-results@{PYTHON_PARITY_PIN}" in job
    assert ".parent-parity" not in job
    assert not (ROOT / ".github/workflows/python-result-parity.yml").exists()


@pytest.mark.parametrize("optimized", [False, True], ids=["normal", "optimized"])
@pytest.mark.parametrize("mismatch", [False, True], ids=["same", "mismatch"])
def test_benchmark_parity_in_both_interpreter_modes(optimized, mismatch):
    patch = "g['sample'] = lambda *args: ['different']" if mismatch else ""
    result = fleet.run_main(ROOT, "scripts/benchmark_directory_sample.py", patch, optimized=optimized)
    if mismatch:
        assert (result.returncode, result.stdout) == (1, ""), result.stderr
        assert "result mismatch" in result.stderr
    else:
        assert result.returncode == 0, result.stderr
        assert result.stdout.startswith("{"), result.stdout


def test_ci_provisions_node_before_tests():
    # The guard is run in bash; on Windows a bare "bash" is the WSL launcher, so that lane checks the step order only.
    job = fleet.workflow_job(ROOT, "test", node_floor=None if os.name == "nt" else 26)
    assert job.index("actions/setup-node@") < job.index("node_major=") < job.index("name: Test with branch coverage")


def test_workflow_actions_are_pinned_by_full_sha_with_version(tmp_path):
    # The first-party composite is verified against its reviewed commit above,
    # not against an upstream release tag. Keep every other action in the scan.
    directory = tmp_path / ".github" / "workflows"
    directory.mkdir(parents=True)
    reviewed = f"uses: {fleet.PARENT}/.github/actions/compare-python-results@{PYTHON_PARITY_PIN}"
    for path in (ROOT / ".github/workflows").glob("*.y*ml"):
        lines = path.read_text(encoding="utf-8").splitlines(keepends=True)
        if path.name == "ci.yml":
            matched = [line for line in lines if line.strip() == reviewed]
            assert len(matched) == 1
            lines = [line for line in lines if line not in matched]
        (directory / path.name).write_text("".join(lines), encoding="utf-8")
    assert fleet.check_actions(tmp_path)


def test_no_per_tool_wrapper_and_readme_documents_the_direct_command():
    assert not (ROOT / "yourself.cjs").exists()
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    assert f"node vendor/py_launch.cjs --env-var {ENV_VAR} -- {TOOL}" in readme
    pkg = json.loads((ROOT / "package.json").read_text(encoding="utf-8"))
    assert pkg["engines"]["node"] == ">=26"


@needs_node
@pytest.mark.parametrize("args,expected_rc", CASES.values(), ids=CASES)
def test_node_matches_python(args, expected_rc):
    via_node, via_python = fleet.node_parity(ROOT, TOOL, ENV_VAR, *args)
    assert via_python[0] == expected_rc
    assert via_node == via_python


@needs_node
def test_vendored_launcher_keeps_its_contract():
    fleet.launcher_contract(ROOT, ENV_VAR)


# 🧰 Scripts: 📝 each one describes itself and ⌨️ one that reads sys.argv declares its arguments (argparse /
# cli_args). Read with ast, never run; the portfolio's script catalog reads the same facts.

class ScriptsDescribeThemselves(unittest.TestCase):
    def test_every_script_has_a_description_and_declared_arguments(self):
        fleet.check_scripts(fleet.repo_root(__file__))

    def test_pull_request_ci_stays_quick(self):
        # ⏱ push limited to branches, superseded PR runs cancelled, every job timed (fleet_check.check_ci)
        fleet.check_ci(fleet.repo_root(__file__))

    def test_root_scripts_import_only_the_standard_library(self):
        root = fleet.repo_root(__file__)
        for path in sorted(root.glob("*.py")):
            if path.name != "conftest.py":
                fleet.check_imports(root, path.name)

    def test_no_top_level_vendor_package_imports(self):
        assert fleet.check_no_vendor_package_imports(ROOT) == []
