"""Core report API: collect, directory_summary, to_json / to_markdown, diagnose,
command_inventory, workspace_facts and listener_ports.

The unittest.TestCase classes also run without pytest or site-packages
(`python -S -m unittest discover -s tests -p test_core.py`, ci.yml runtime job).
"""

import ast, io, json, random, shutil, subprocess, sys, tempfile, unittest
from contextlib import ExitStack, redirect_stdout
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

try:
    import pytest
except ImportError:  # `python -S` (no site-packages): only the unittest.TestCase classes below run.
    class _NoPytest:  # pytest-style tests stay defined but are never collected by unittest
        def __getattr__(self, name): return self
        def __call__(self, *args, **kwargs):
            return args[0] if len(args) == 1 and not kwargs and callable(args[0]) else self
    pytest = _NoPytest()

import yourself


from scripts.yourself_support import load_vendored


_cli_args = load_vendored("yourself_cli_args", "vendor/cli_args.py")
Command = _cli_args.Command
run_cli = _cli_args.run_cli
run_command = _cli_args.run_command


# ── collect / directory_summary / to_json / to_markdown (stdlib only) ─────────────────────────

ROOT = Path(__file__).resolve().parents[1]


def run_copy(directory, module, code):
    """Copy yourself.py alone into ``directory`` as ``<module>.py``; run ``code`` there in a fresh interpreter."""
    shutil.copy(ROOT / "yourself.py", Path(directory) / (module + ".py"))
    return run_command(Command((sys.executable, "-B", "-c", code)), cwd=directory, timeout=20)


class DirectoryInventoryTests(unittest.TestCase):
    def test_hidden_generated_metadata_and_no_content_reads(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "__pycache__").mkdir()
            (root / "__pycache__" / "a.pyc").write_bytes(b"test")
            (root / ".venv").mkdir()
            (root / ".venv" / "demo.dist-info").mkdir()
            (root / ".venv" / "demo.dist-info" / "INSTALLER").write_text("uv")
            with patch.object(Path, "open", side_effect=AssertionError("content read")), \
                 patch.object(yourself.subprocess, "Popen", side_effect=AssertionError("execution")):
                report = yourself.directory_inventory(root)
            self.assertTrue(report["complete"])
            self.assertEqual(report["visited"], 5)
            rows = {row["path"]: row for row in report["entries"]}
            self.assertEqual(list(rows), sorted(rows))
            self.assertEqual(rows["__pycache__/a.pyc"]["size"], 4)
            self.assertEqual(rows[".venv/demo.dist-info/INSTALLER"]["kind"], "file")
            self.assertNotIn(str(root), yourself.to_json(report))

    def test_limits_and_exact_entry_budget(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "sub").mkdir()
            (root / "sub" / "file").touch()
            self.assertTrue(yourself.directory_inventory(root, max_entries=2)["complete"])
            report = yourself.directory_inventory(root, max_entries=1)
            self.assertFalse(report["complete"])
            self.assertEqual(report["visited"], 1)
            self.assertEqual(report["limits"], ["max_entries"])
            report = yourself.directory_inventory(root, max_depth=1)
            self.assertFalse(report["complete"])
            self.assertEqual(report["limits"], ["max_depth"])
            self.assertEqual(report["entries"], [{"path": "sub", "kind": "directory"}])
            for value in (True, 0, -1, 1.0):
                for key in ("max_entries", "max_depth"):
                    with self.subTest(key=key, value=value), self.assertRaises(ValueError):
                        yourself.directory_inventory(root, **{key: value})

    def test_directory_error_is_not_complete(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "sub").mkdir()
            real_scandir = yourself.os.scandir

            def scan(path):
                if Path(path) == root / "sub":
                    raise PermissionError("do not disclose this message")
                return real_scandir(path)

            with patch.object(yourself.os, "scandir", side_effect=scan):
                report = yourself.directory_inventory(root)
            self.assertFalse(report["complete"])
            self.assertEqual(report["errors"], [{"path": "sub", "reason": "PermissionError"}])

    def test_reparse_root_rejected_without_scan(self):
        info = SimpleNamespace(st_mode=yourself.stat.S_IFDIR,
                               st_file_attributes=yourself.stat.FILE_ATTRIBUTE_REPARSE_POINT)
        with patch.object(Path, "lstat", return_value=info), \
             patch.object(yourself.os, "scandir", side_effect=AssertionError("scan")):
            with self.assertRaises(ValueError):
                yourself.directory_inventory("junction")

    def test_file_root_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            file = Path(tmp) / "file"
            file.touch()
            with self.assertRaises(ValueError):
                yourself.directory_inventory(file)

    def test_symlink_not_followed(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "workspace").mkdir()
            (root / "outside").mkdir()
            (root / "outside" / "secret").touch()
            link = root / "workspace" / "link"
            try:
                link.symlink_to(root / "outside", target_is_directory=True)
            except (OSError, NotImplementedError):
                self.skipTest("symlinks unavailable on this test host")
            report = yourself.directory_inventory(root / "workspace")
            self.assertTrue(report["complete"])
            self.assertEqual(report["entries"], [{"path": "link", "kind": "symlink"}])
            with self.assertRaises(ValueError):
                yourself.directory_inventory(link)

    def test_real_python_cold_warm_and_write_suppression(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "inventory_fixture.py").write_text("value = 42\n", encoding="utf-8")

            def run(*flags):
                result = run_command(Command((sys.executable, "-E", "-S", *flags, "-c",
                                              "import inventory_fixture; print(inventory_fixture.value)")),
                                     cwd=root, timeout=20, max_output_bytes=4096)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(result.stdout.strip(), "42")
                report = yourself.directory_inventory(root)
                self.assertTrue(report["complete"])
                return report

            before = yourself.directory_inventory(root)
            self.assertTrue(before["complete"])
            suppressed = run("-B")
            self.assertEqual(before, suppressed)
            cold = run()
            pycs = [row for row in cold["entries"] if row["path"].endswith(".pyc")]
            self.assertEqual(len(pycs), 1)
            self.assertTrue(pycs[0]["path"].startswith("__pycache__/inventory_fixture."))
            self.assertGreater(pycs[0]["size"], 0)
            self.assertEqual(cold, run())
            # Existing bytecode remains present with -B; absence of writes
            # does not imply absence of reads or prove a cache hit.
            self.assertEqual(cold, run("-B"))


class ProcessFactsTests(unittest.TestCase):
    def test_current_process_is_read_only(self):
        with patch.object(yourself.os, "kill", side_effect=AssertionError("signal sent")), \
             patch.object(yourself.subprocess, "Popen", side_effect=AssertionError("process started")):
            facts = yourself.process_facts()
        self.assertEqual(facts["pid"], yourself.os.getpid())
        self.assertTrue(facts["self"])
        self.assertEqual(facts["ppid"], {"ok": True, "value": yourself.os.getppid()})
        for key, name in (("pgid", "getpgid"), ("sid", "getsid")):
            query = getattr(yourself.os, name, None)
            expected = {"ok": True, "value": query(facts["pid"])} if query else {
                "ok": False, "reason": "unsupported"}
            self.assertEqual(facts[key], expected)

    def test_target_queries_keep_independent_results(self):
        import errno
        with patch.object(yourself.os, "getpid", return_value=10), \
             patch.object(yourself.os, "getpgid", return_value=20, create=True) as group, \
             patch.object(yourself.os, "getsid", side_effect=PermissionError(errno.EPERM, "denied"), create=True) as session:
            facts = yourself.process_facts(21)
        group.assert_called_once_with(21)
        session.assert_called_once_with(21)
        self.assertFalse(facts["self"])
        self.assertEqual(facts["ppid"], {"ok": False, "reason": "not_observed"})
        self.assertEqual(facts["pgid"], {"ok": True, "value": 20})
        self.assertEqual(facts["sid"], {"ok": False, "reason": "PermissionError", "errno": errno.EPERM})

    def test_missing_and_unsupported_are_not_success(self):
        import errno
        with patch.object(yourself.os, "getpgid", side_effect=ProcessLookupError(errno.ESRCH, "gone"), create=True), \
             patch.object(yourself.os, "getsid", None, create=True):
            facts = yourself.process_facts(123)
        self.assertEqual(facts["pgid"], {"ok": False, "reason": "ProcessLookupError", "errno": errno.ESRCH})
        self.assertEqual(facts["sid"], {"ok": False, "reason": "unsupported"})

    def test_reject_invalid_handles_before_query(self):
        with patch.object(yourself.os, "getpgid", side_effect=AssertionError("queried"), create=True):
            for pid in (0, -1, True, "12", 1.0, 2**31):
                with self.subTest(pid=pid), self.assertRaises(ValueError):
                    yourself.process_facts(pid)


class FactsTests(unittest.TestCase):
    def test_collect_default_without_sensitive_data_or_io(self):
        with patch.object(Path, "open", side_effect=AssertionError("file read")), \
             patch.object(yourself.os, "scandir", side_effect=AssertionError("scan")), \
             patch.object(yourself.platform, "node", side_effect=AssertionError("host")):
            facts = yourself.collect()
        self.assertEqual(facts["schema_version"], 1)
        self.assertIsNone(facts["host"])
        self.assertIsNone(facts["directory"])
        self.assertEqual(facts["runtime"]["version"], yourself.platform.python_version())
        self.assertEqual(set(facts), {"schema_version", "os", "runtime", "host", "directory"})

    def test_host_opt_in(self):
        with patch.object(yourself.platform, "node", return_value="test-host"):
            self.assertEqual(yourself.collect(include_host=True)["host"], {"name": "test-host"})

    def test_shallow_counts_and_sorted_sample(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "z.txt").write_text("do not inspect contents")
            (root / ".hidden").write_text("secret")
            (root / "a").mkdir()
            (root / "a" / "nested").write_text("nested")
            with patch.object(Path, "open", side_effect=AssertionError("content read")):
                facts = yourself.collect(directory=root, sample_size=2)
            summary = facts["directory"]
            self.assertEqual(summary["counts"], {"files": 2, "directories": 1,
                                                "symlinks": 0, "other": 0})
            self.assertEqual(summary["sample"], [".hidden", "a"])
            self.assertEqual(summary["errors"], [])
            self.assertEqual(yourself.directory_summary(root, sample_size=0)["sample"], [])

    def test_symlink_count_and_root_rejection(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            target = root / "target"
            target.mkdir()
            link = root / "link"
            try:
                link.symlink_to(target, target_is_directory=True)
            except OSError:
                self.skipTest("symlink creation unavailable")
            self.assertEqual(yourself.directory_summary(root)["counts"]["symlinks"], 1)
            with self.assertRaises(ValueError):
                yourself.directory_summary(link)

    def test_invalid_roots_and_samples(self):
        with tempfile.TemporaryDirectory() as tmp:
            for sample in (-1, True, 1.5):
                with self.assertRaises(ValueError):
                    yourself.directory_summary(tmp, sample_size=sample)
            with self.assertRaises(FileNotFoundError):
                yourself.directory_summary(Path(tmp) / "missing")
            path = Path(tmp) / "file"
            path.touch()
            with self.assertRaises(ValueError):
                yourself.directory_summary(path)
            with patch.object(yourself.os, "scandir", side_effect=PermissionError):
                with self.assertRaises(PermissionError):
                    yourself.directory_summary(tmp)

    def test_json_deterministic_and_round_trip(self):
        facts = yourself.collect()
        result = yourself.to_json(facts)
        self.assertEqual(json.loads(result), facts)
        self.assertEqual(result, yourself.to_json(dict(reversed(list(facts.items())))))
        with self.assertRaises(ValueError):
            yourself.to_json({"value": float("nan")})

    def test_markdown_controls_html_and_table_delimiters(self):
        facts = {"os": {"system": "x|`<script>\n\x00\x1b"}, "runtime": {}, "host": None,
                 "directory": None}
        result = yourself.to_markdown(facts)
        self.assertIn("&#124;", result)
        self.assertIn("&#96;", result)
        self.assertIn("&lt;script&gt;", result)
        self.assertIn("\\u0000", result)
        self.assertNotIn("\x1b", result)
        self.assertNotIn("<script>", result)
        self.assertEqual(result, yourself.to_markdown(facts))


class IntegrationTests(unittest.TestCase):
    def test_vendored_module_import_is_inert(self):
        with tempfile.TemporaryDirectory() as tmp:
            proc = run_copy(tmp, "vendor_self",
                "import vendor_self as y; assert y.collect()['runtime']['version']; "
                "assert y.to_markdown(y.collect()).startswith('# Environment')")
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertEqual(proc.stdout, "")

    def test_stdlib_only_no_network_imports(self):
        tree = ast.parse((ROOT / "yourself.py").read_text(encoding="utf-8"))
        # socket is allowed only inside the explicit opt-in reachability helpers (--reach).
        opt_in = {"reach", "_reach_one", "_connect_via"}
        allowed = {id(n) for f in ast.walk(tree) if isinstance(f, ast.FunctionDef) and f.name in opt_in
                   for n in ast.walk(f)}
        self.assertTrue(allowed)
        modules = []
        for node in ast.walk(tree):
            if id(node) in allowed and isinstance(node, (ast.Import, ast.ImportFrom)):
                self.assertTrue(all(a.name in ("socket", "ssl", "time", "base64") for a in node.names))
                continue
            if isinstance(node, ast.Import):
                modules.extend(a.name.split(".")[0] for a in node.names)
            elif isinstance(node, ast.ImportFrom):
                modules.append(node.module.split(".")[0])
        stdlib_names = getattr(sys, "stdlib_module_names", None)
        if stdlib_names is not None:
            for name in modules:
                self.assertIn(name, stdlib_names)
        self.assertFalse(set(modules) & {"socket", "http"})

    def test_cli_from_other_directory(self):
        with tempfile.TemporaryDirectory() as tmp:
            script = ROOT / "scripts/yourself_cli.py"
            proc = run_cli(script, "--format", "json", "--directory", tmp, cwd=tmp, timeout=20)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            facts = proc.json()
            self.assertEqual(facts["directory"]["counts"]["files"], 0)
            bad = run_cli(script, "--directory", Path(tmp) / "missing", cwd=tmp, timeout=20)
            self.assertEqual(bad.returncode, 2)
            self.assertEqual(bad.stdout, "")


# ── workspace markers and presence-only tools (stdlib only) ───────────────────────────────────

class WorkspaceRuntimeTests(unittest.TestCase):
    def test_alias_and_manifest_spelling(self):
        for spelling, expected in [('justfile', ['justfile']), ('Justfile', ['justfile']),
                                   ('pixi.toml', ['pixi.toml']), ('Pixi.toml', [])]:
            with self.subTest(spelling=spelling), tempfile.TemporaryDirectory() as tmp:
                (Path(tmp) / spelling).touch()
                self.assertEqual(yourself.workspace_facts(tmp)['markers'], expected)

    def test_directory_marker_and_presence_only(self):
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / '.venv').mkdir()
            self.assertEqual(yourself.workspace_facts(tmp)['markers'], ['.venv'])
        with patch.object(yourself.shutil, 'which', return_value='/trusted/tool'), \
             patch.object(yourself.subprocess, 'run', side_effect=AssertionError('execution')):
            rows = yourself.command_inventory(['poetry', 'pixi', 'swift', 'rye'], versions=True)
        self.assertTrue(all(row['status'] == 'presence_only' for row in rows))


# ── diagnose() from fake observations, never real probes (stdlib only) ────────────────────────

class DiagnoseRuntimeTests(unittest.TestCase):
    def setUp(self):
        stack = ExitStack()
        self.addCleanup(stack.close)
        self.system = stack.enter_context(patch.object(yourself.platform, 'system', return_value='Linux'))
        # create=False checks that the API exists on the tested runtime floor.
        self.release = stack.enter_context(patch.object(yourself.platform, 'freedesktop_os_release',
            return_value={'ID': 'fake-linux', 'VERSION_ID': '1', 'PRIVATE': 'not-reported'}))
        self.collect = stack.enter_context(patch.object(yourself, 'collect', return_value={
            'schema_version': 1,
            'os': {'system': 'Linux', 'release': 'fake', 'machine': 'fake'},
            'runtime': {'implementation': 'CPython', 'version': '3.11.0', 'bits': 64},
            'host': None, 'directory': None,
        }))
        stack.enter_context(patch.object(yourself.shutil, 'which', return_value='/fake/tool'))
        self.command_run = stack.enter_context(patch.object(yourself.subprocess, 'run',
            side_effect=AssertionError('tool execution is not allowed')))
        self.open = stack.enter_context(patch('builtins.open',
            side_effect=AssertionError('real file reads are not allowed')))
        stack.enter_context(patch.object(Path, 'read_text',
            side_effect=AssertionError('real file reads are not allowed')))
        self.workspace = stack.enter_context(patch.object(yourself, 'workspace_facts',
            return_value={'markers': [], 'storage': None, 'errors': []}))
        for name in ('session_facts', 'resource_facts', 'runtime_facts', 'version_pins'):
            stack.enter_context(patch.object(yourself, name, return_value=None))
        stack.enter_context(patch.object(yourself, 'python_packages', return_value={
            'count': 0, 'installers': {}, 'complete': True, 'errors': []}))
        for name in ('probe_all', 'network_facts', 'container_facts', 'hosts_facts', 'listener_ports'):
            stack.enter_context(patch.object(yourself, name,
                side_effect=AssertionError('unexpected environment probe')))

    def test_linux_diagnose_reads_only_mocked_release_fields(self):
        report = yourself.diagnose(commands=['python', 'git', 'pip', 'uv'])
        self.assertEqual(report['os_release'], {'ID': 'fake-linux', 'VERSION_ID': '1'})
        self.assertTrue(all(row['available'] and row['status'] == 'not_requested'
                            for row in report['commands']))
        self.assertNotIn('not-reported', yourself.to_json(report))
        self.release.assert_called_once_with()
        self.collect.assert_called_once_with(include_host=False)
        self.system.assert_not_called()
        self.workspace.assert_not_called()
        self.command_run.assert_not_called()
        self.open.assert_not_called()

    def test_unreadable_release_is_not_a_crash_or_a_message_leak(self):
        for error in (OSError('private filesystem location'),
                      UnicodeDecodeError('utf-8', b'\xff', 0, 1, 'private filesystem location')):
            with self.subTest(error=type(error).__name__):
                self.release.side_effect = error
                self.release.reset_mock()
                report = yourself.diagnose(commands=[])
                self.assertIsNone(report['os_release'])
                self.assertEqual(report['runtime']['implementation'], 'CPython')
                self.assertNotIn('private filesystem', yourself.to_json(report))
                self.release.assert_called_once_with()
        self.command_run.assert_not_called()

    def test_non_linux_does_not_request_os_release(self):
        for system in ('Darwin', 'Windows'):
            with self.subTest(system=system):
                self.collect.return_value['os']['system'] = system
                report = yourself.diagnose(commands=[])
                self.assertIsNone(report['os_release'])
        self.system.assert_not_called()
        self.release.assert_not_called()
        self.command_run.assert_not_called()

    def test_cli_exercises_diagnose_without_real_observations(self):
        output = io.StringIO()
        with redirect_stdout(output):
            result = yourself.main(['--no-network', '--no-probes', '--format', 'json'])
        self.assertEqual(result, 0)
        report = json.loads(output.getvalue())
        self.assertEqual(report['os_release'], {'ID': 'fake-linux', 'VERSION_ID': '1'})
        self.assertEqual(report['python_packages']['count'], 0)
        self.assertTrue(all(row['status'] == 'not_requested' for row in report['commands']))
        self.release.assert_called_once_with()
        self.workspace.assert_called_once_with('.')
        self.command_run.assert_not_called()
        self.open.assert_not_called()


# ── diagnose, command_inventory, workspace_facts, listener_ports ──────────────────────────────

def test_default_diagnostics_never_execute_or_connect(monkeypatch):
    def forbidden(*args, **kwargs):
        pytest.fail('default diagnosis executed a command')
    monkeypatch.setattr(yourself.subprocess, 'run', forbidden)
    monkeypatch.setattr(yourself.shutil, 'which', lambda name: None)
    report = yourself.diagnose()
    assert report['host'] is None
    assert report['workspace'] is None
    assert report['listeners'] is None
    assert {t['name'] for t in report['commands']} >= {'docker', 'goma', 'gomacc', 'python'}
    assert next(t for t in report['commands'] if t['name'] == 'python')['available']
    assert 'repository' not in report
    assert 'Tools' in yourself.to_markdown(report)


@pytest.mark.parametrize('output,code,status,version', [
    (b'git version 2.47.1\nsecret=sentinel-secret', 0, 'measured', '2.47.1'),
    (b'sentinel-secret', 0, 'unrecognized_version', None),
    (b'version 1.2.3 sentinel-secret', 2, 'nonzero_exit', None),
])
def test_fixed_version_argv_and_no_output_leak(monkeypatch, output, code, status, version):
    monkeypatch.setattr(yourself.shutil, 'which', lambda name: '/trusted/git')
    def run(argv, **kwargs):
        assert argv == ['/trusted/git', '--version']
        assert kwargs['shell'] is False
        assert kwargs['stdin'] == subprocess.DEVNULL
        assert kwargs['timeout'] == 1
        assert 'cwd' not in kwargs
        return SimpleNamespace(stdout=output, stderr=b'error=sentinel-secret', returncode=code)
    monkeypatch.setattr(yourself.subprocess, 'run', run)
    rows = yourself.command_inventory(['git'], versions=True, timeout=1)
    assert rows == [{'name': 'git', 'available': True, 'version': version, 'status': status}]
    assert 'sentinel-secret' not in json.dumps(rows)
    assert '/trusted' not in json.dumps(rows)


@pytest.mark.parametrize('stdout,stderr,code,status,version', [
    (b'v22.14.0\n', b'', 0, 'measured', '22.14.0'),
    (b'v22.14.0\r\n', b'warning 9.8.7', 0, 'measured', '22.14.0'),
    (b'', b'v22.14.0\n', 0, 'unrecognized_version', None),
    (b'error: expected 22.14.0', b'', 0, 'unrecognized_version', None),
    (b'v22.14.0\nextra output', b'', 0, 'unrecognized_version', None),
    (b'v22.14.0\n', b'', 1, 'nonzero_exit', None),
    (b'v22.14.0' + b' ' * 8192, b'', 0, 'unrecognized_version', None),
])
def test_node_v_prefixed_version_is_normalized(monkeypatch, stdout, stderr, code, status, version):
    monkeypatch.setattr(yourself.shutil, 'which', lambda name: '/trusted/node')
    def run(argv, **kwargs):
        assert argv == ['/trusted/node', '--version']
        return SimpleNamespace(stdout=stdout, stderr=stderr, returncode=code)
    monkeypatch.setattr(yourself.subprocess, 'run', run)
    assert yourself.command_inventory(['node'], versions=True) == [
        {'name': 'node', 'available': True, 'version': version, 'status': status}]


@pytest.mark.parametrize('stdout,stderr,code,status,version,merge_tree', [
    (b'git version 2.47.1\n', b'', 0, 'measured', '2.47.1', True),
    (b'git version 2.37.9\n', b'', 0, 'measured', '2.37.9', False),
    (b'git version 2.56.1.windows.2\r\n', b'', 0, 'measured', '2.56.1', True),
    (b'git version 2.39.5 (Apple Git-154)\n', b'', 0, 'measured', '2.39.5', True),
    (b'error: expected 9.8.7', b'', 0, 'unrecognized_version', None, None),
    (b'', b'git version 9.8.7', 0, 'unrecognized_version', None, None),
    (b'git version 2.47.1 diagnostic 9.8.7', b'', 0, 'unrecognized_version', None, None),
    (b'git version 2.47.1' + b' ' * 8192, b'', 0, 'unrecognized_version', None, None),
    (b'warning 9.8.7\ngit version 2.47.1', b'', 0, 'unrecognized_version', None, None),
    (b'git version 2.47.1', b'', 1, 'nonzero_exit', None, None),
])
def test_git_version_evidence_and_capability(monkeypatch, stdout, stderr, code, status, version, merge_tree):
    monkeypatch.setattr(yourself.shutil, 'which', lambda name: '/trusted/git')
    calls = []
    def run(argv, **kwargs):
        calls.append(argv)
        return SimpleNamespace(stdout=stdout, stderr=stderr, returncode=code)
    monkeypatch.setattr(yourself.subprocess, 'run', run)
    row = yourself.command_inventory(['git', 'git'], versions=True)[0]
    assert row == {'name': 'git', 'available': True, 'version': version, 'status': status}
    assert yourself._git_runtime_fact(row) == {
        'version': version, 'status': status, 'merge_tree_write_tree': merge_tree}
    assert calls == [['/trusted/git', '--version']]


@pytest.mark.parametrize('exception,status', [
    (subprocess.TimeoutExpired(['git'], 1), 'timeout'), (PermissionError(), 'execution_error')])
def test_probe_failures_preserved(monkeypatch, exception, status):
    monkeypatch.setattr(yourself.shutil, 'which', lambda name: '/trusted/git')
    def run(*args, **kwargs):
        raise exception
    monkeypatch.setattr(yourself.subprocess, 'run', run)
    assert yourself.command_inventory(['git'], versions=True)[0]['status'] == status


def test_presence_only_and_missing_never_run(monkeypatch):
    monkeypatch.setattr(yourself.shutil, 'which', lambda name: None if name == 'rg' else '/trusted/tool')
    def forbidden(*args, **kwargs):
        pytest.fail('presence-only command ran')
    monkeypatch.setattr(yourself.subprocess, 'run', forbidden)
    rows = yourself.command_inventory(['flutter', 'goma', 'podman', 'mise', 'just', 'rg'], versions=True)
    assert [t['status'] for t in rows] == ['presence_only', 'presence_only', 'presence_only', 'presence_only', 'presence_only', 'not_found']


def test_new_workspace_markers(tmp_path):
    (tmp_path / 'Makefile').touch()
    (tmp_path / 'Cargo.toml').touch()
    (tmp_path / 'go.mod').touch()
    (tmp_path / 'tsconfig.json').touch()
    report = yourself.workspace_facts(tmp_path)
    assert report['markers'] == ['Makefile', 'Cargo.toml', 'go.mod', 'tsconfig.json']


@pytest.mark.parametrize('timeout', [0, -1, True, '2', float('nan'), float('inf'), 31])
def test_invalid_timeout(timeout):
    with pytest.raises(ValueError):
        yourself.command_inventory(timeout=timeout)


def test_validate_all_names_before_any_probe(monkeypatch):
    def forbidden(*args, **kwargs):
        pytest.fail('invalid names triggered discovery')
    monkeypatch.setattr(yourself.shutil, 'which', forbidden)
    with pytest.raises(ValueError):
        yourself.command_inventory(['git', 'sh'])
    with pytest.raises(TypeError):
        yourself.command_inventory('git')


def test_workspace_marker_presence_not_contents(monkeypatch, tmp_path):
    (tmp_path / 'Dockerfile').write_text('sentinel-secret', encoding='utf-8')
    (tmp_path / 'pubspec.yaml').touch()
    (tmp_path / 'package.json').mkdir()  # Directory is not a file marker.
    (tmp_path / '.goma').mkdir()
    def forbidden(*args, **kwargs):
        pytest.fail('workspace read file contents')
    monkeypatch.setattr(Path, 'open', forbidden)
    report = yourself.workspace_facts(tmp_path)
    assert report['markers'] == ['pubspec.yaml', 'Dockerfile', '.goma']
    assert report['storage']['total_bytes'] > 0
    assert not report['errors']
    assert 'sentinel-secret' not in json.dumps(report)
    with pytest.raises(ValueError):
        yourself.workspace_facts(tmp_path / 'Dockerfile')


def test_workspace_errors_and_symlink_marker(monkeypatch, tmp_path):
    (tmp_path / 'Dockerfile').touch()
    original = Path.lstat
    def lstat(path, *args, **kwargs):
        if path.name == 'Dockerfile':
            raise PermissionError
        return original(path, *args, **kwargs)
    monkeypatch.setattr(Path, 'lstat', lstat)
    def fail_disk(path):
        raise PermissionError
    monkeypatch.setattr(yourself.shutil, 'disk_usage', fail_disk)
    report = yourself.workspace_facts(tmp_path)
    assert report['storage'] is None
    assert report['errors'] == [{'marker': 'Dockerfile', 'reason': 'PermissionError'},
                               {'marker': 'storage', 'reason': 'PermissionError'}]


def test_proc_listener_ports_are_not_network_scans(monkeypatch, tmp_path):
    monkeypatch.setattr(yourself.platform, 'system', lambda: 'Linux')
    net = tmp_path / 'net'
    net.mkdir()
    (net / 'tcp').write_text('header\n 0: 0100007F:1F90 00000000:0000 0A\n'
                            ' 1: 0100007F:1234 00000000:0000 01\n'
                            ' short\n 2: malformed 0000 0A\n'
                            ' 3: 0000:10000 0000 0A\n', encoding='ascii')
    (net / 'tcp6').write_text('header\n 0: 00000000:01BB 0000:0000 0A\n'
                             ' 1: 00000000:1F90 0000:0000 0A\n', encoding='ascii')
    result = yourself.listener_ports(proc_root=tmp_path)
    assert result == {'measured': True, 'tcp_ports': [443, 8080], 'errors': ['malformed_tcp']}
    assert '0100007F' not in json.dumps(result)


def test_proc_unavailable_empty_and_partial(monkeypatch, tmp_path):
    monkeypatch.setattr(yourself.platform, 'system', lambda: 'Windows')
    assert yourself.listener_ports()['errors'] == ['unsupported_platform']
    monkeypatch.setattr(yourself.platform, 'system', lambda: 'Linux')
    assert not yourself.listener_ports(proc_root=tmp_path)['measured']
    net = tmp_path / 'net'
    net.mkdir()
    (net / 'tcp').write_text('header\n', encoding='ascii')
    result = yourself.listener_ports(proc_root=tmp_path)
    assert result['measured'] and result['tcp_ports'] == []
    assert result['errors'] == ['tcp6:FileNotFoundError']
    (net / 'tcp6').write_text('header\n', encoding='ascii')
    assert yourself.listener_ports(proc_root=tmp_path)['errors'] == []


def test_diagnose_optional_observations_and_os_release_failure(monkeypatch, tmp_path):
    monkeypatch.setattr(yourself.platform, 'system', lambda: 'Linux')
    monkeypatch.setattr(yourself.platform, 'freedesktop_os_release', lambda: {'ID': 'debian', 'VERSION_ID': '12', 'SECRET': 'sentinel-secret'})
    monkeypatch.setattr(yourself, 'listener_ports', lambda: {'measured': True, 'tcp_ports': [], 'errors': []})
    report = yourself.diagnose(directory=tmp_path, ports=True, commands=[])
    assert report['os_release'] == {'ID': 'debian', 'VERSION_ID': '12'}
    assert report['workspace']['storage']
    assert 'sentinel-secret' not in yourself.to_json(report)
    assert 'workspace:' in yourself.to_markdown(report)
    def fail_release():
        raise OSError
    monkeypatch.setattr(yourself.platform, 'freedesktop_os_release', fail_release)
    assert yourself.diagnose(commands=[])['os_release'] is None


def test_cli_explicit_version_context(tmp_path):
    proc = run_cli(ROOT / 'scripts/yourself_cli.py', '--diagnose', '--versions', '--command', 'python',
                   '--directory', tmp_path, '--format', 'json', timeout=20)
    assert proc.returncode == 0, proc.stderr
    facts = proc.json()
    assert facts['commands'][0]['version'] == yourself.platform.python_version()
    assert facts['workspace']['markers'] == []
    assert facts['host'] is None and facts['listeners'] is None


def test_workspace_symlink_markers_ignored(tmp_path):
    target = tmp_path / 'target'
    target.touch()
    link = tmp_path / 'Dockerfile'
    try:
        link.symlink_to(target)
    except OSError:
        pytest.skip('symlinks unavailable')
    assert 'Dockerfile' not in yourself.workspace_facts(tmp_path)['markers']


def test_extended_api_standalone_vendor(tmp_path):
    proc = run_copy(tmp_path, 'standalone',
        "import standalone as y; f=y.diagnose(commands=[]); "
        "assert f['commands'] == []; assert 'Environment' in y.to_markdown(f)")
    assert proc.returncode == 0, proc.stderr
    assert proc.stdout == ''


@pytest.mark.parametrize('spelling', ['justfile', 'Justfile'])
def test_justfile_alias_has_canonical_name(tmp_path, spelling):
    (tmp_path / spelling).touch()
    assert yourself.workspace_facts(tmp_path)['markers'] == ['justfile']


def test_case_variants_are_one_logical_marker(monkeypatch, tmp_path):
    # Simulate both actual directory entries even on case-insensitive hosts.
    monkeypatch.setattr(Path, 'iterdir', lambda root: iter([root / 'justfile', root / 'Justfile']))
    original = Path.lstat
    monkeypatch.setattr(Path, 'lstat', lambda path: SimpleNamespace(st_mode=0o100644)
                        if path.name in ('justfile', 'Justfile') else original(path))
    assert yourself.workspace_facts(tmp_path)['markers'] == ['justfile']


@pytest.mark.parametrize('system', ['Windows', 'Darwin', 'Linux'])
@pytest.mark.parametrize('spelling,expected', [('pixi.toml', ['pixi.toml']), ('Pixi.toml', []),
                                             ('JUSTFILE', []), ('Justfile', ['justfile'])])
def test_marker_spelling_independent_of_os(monkeypatch, tmp_path, system, spelling, expected):
    monkeypatch.setattr(yourself.platform, 'system', lambda: system)
    (tmp_path / spelling).touch()
    original = Path.lstat
    # Emulate case-insensitive lstat: even unregistered casing would resolve.
    monkeypatch.setattr(Path, 'lstat', lambda path: SimpleNamespace(st_mode=0o100644)
                        if path.name.casefold() == spelling.casefold() else original(path))
    assert yourself.workspace_facts(tmp_path)['markers'] == expected


def test_distinct_hardlinked_markers_are_preserved(tmp_path):
    first = tmp_path / 'pyproject.toml'
    first.touch()
    (tmp_path / 'requirements.txt').hardlink_to(first)
    assert yourself.workspace_facts(tmp_path)['markers'] == ['pyproject.toml', 'requirements.txt']


def test_all_added_presence_tools_never_execute(monkeypatch):
    names = ('poetry pdm pixi task brew bash zsh fish git-lfs mvn gradle ruby bundle mix nix rye '
             'conda winget apt dnf yum pacman scoop choco gem swift bazel meson mypy grep sed awk '
             'find fd ag ack tree fzf pipenv mamba virtualenv black corepack javac php composer '
             'elixir gzip bzip2 xz zstd 7z patch diff rsync docker-compose podman-compose yq').split()
    monkeypatch.setattr(yourself.shutil, 'which', lambda name: '/trusted/' + name)
    def forbidden(*args, **kwargs):
        pytest.fail('presence-only command ran')
    monkeypatch.setattr(yourself.subprocess, 'run', forbidden)
    assert all(row['status'] == 'presence_only' for row in yourself.command_inventory(names, versions=True))


def test_ruff_fixed_opt_in_version(monkeypatch):
    monkeypatch.setattr(yourself.shutil, 'which', lambda name: '/trusted/ruff')
    def run(argv, **kwargs):
        assert argv == ['/trusted/ruff', '--version']
        assert kwargs['shell'] is False
        return SimpleNamespace(stdout=b'ruff 0.8.0\n', stderr=b'', returncode=0)
    monkeypatch.setattr(yourself.subprocess, 'run', run)
    assert yourself.command_inventory(['ruff'], versions=True) == [
        {'name': 'ruff', 'available': True, 'version': '0.8.0', 'status': 'measured'}]


def test_workspace_listing_error_is_not_absence(monkeypatch, tmp_path):
    def fail(root):
        raise PermissionError
    monkeypatch.setattr(Path, 'iterdir', fail)
    assert yourself.workspace_facts(tmp_path)['errors'] == [
        {'marker': 'workspace', 'reason': 'PermissionError'}]


def test_all_new_workspace_markers(tmp_path):
    names = ('justfile Taskfile.yml Taskfile.yaml flake.nix pixi.toml Brewfile .python-version '
             '.node-version .tool-versions .mise.toml poetry.lock pdm.lock uv.lock Pipfile '
             'pom.xml build.gradle build.gradle.kts Gemfile mix.exs default.nix bun.lockb '
             'bunfig.toml Rakefile build.sbt .pre-commit-config.yaml mise.toml ruff.toml .ruff.toml').split()
    for name in names:
        (tmp_path / name).touch()
    (tmp_path / '.venv').mkdir()
    report = yourself.workspace_facts(tmp_path)
    assert set(report['markers']) == set(names) | {'.venv'}
    assert len(report['markers']) == len(names) + 1


# ── directory_summary: bounds, sorted sample, entry errors and Markdown ───────────────────────

class Entries:
    """Fake os.scandir() context: yields the given entries; plain names become regular files."""
    def __init__(self, entries):
        self.entries = entries

    def __enter__(self):
        return iter(SimpleNamespace(name=entry, is_symlink=lambda: False, is_dir=lambda **kw: False,
                                    is_file=lambda **kw: True) if isinstance(entry, str) else entry
                    for entry in self.entries)

    def __exit__(self, *args):
        pass


@pytest.mark.parametrize('sample_size', [0, 1, 2, 10])
def test_sample_bounds_and_order(tmp_path, sample_size):
    for name in ['z', '日本', 'a']:
        (tmp_path / name).touch()
    report = yourself.directory_summary(tmp_path, sample_size=sample_size)
    assert report['sample'] == sorted(['z', '日本', 'a'])[:sample_size]
    assert report['counts']['files'] == 3


@pytest.mark.parametrize('value', [-1, True, '1', 1.5, None])
def test_invalid_sample(tmp_path, value):
    with pytest.raises(ValueError):
        yourself.directory_summary(tmp_path, sample_size=value)


def test_entry_error_preserved(monkeypatch, tmp_path):
    entry = Mock(name='entry')
    entry.name = 'unreadable'
    entry.is_symlink.side_effect = PermissionError
    monkeypatch.setattr(yourself.os, 'scandir', lambda path: Entries([entry]))
    report = yourself.directory_summary(tmp_path)
    assert report['errors'] == [{'name': 'unreadable', 'reason': 'PermissionError'}]
    assert sum(report['counts'].values()) == 0


def test_directory_markdown_unicode_and_shallow_data(tmp_path):
    (tmp_path / '日本.txt').touch()
    facts = yourself.collect(directory=tmp_path)
    markdown = yourself.to_markdown(facts)
    assert 'immediate entries only' in markdown
    assert '日本.txt' in markdown
    assert json.loads(yourself.to_json(facts)) == facts


def test_no_project_or_git_facts(tmp_path):
    (tmp_path / 'README.md').write_text('fictional project', encoding='utf-8')
    (tmp_path / '.git').mkdir()
    facts = yourself.collect(directory=tmp_path)
    assert 'repository' not in facts
    assert 'project' not in facts
    assert 'fictional project' not in yourself.to_json(facts)


def test_other_entry_type(tmp_path):
    import os
    if not hasattr(os, 'mkfifo'):
        pytest.skip('FIFO unavailable')
    os.mkfifo(tmp_path / 'fifo')
    assert yourself.directory_summary(tmp_path)['counts']['other'] == 1


def test_sample_matches_sorted_reference(tmp_path):
    rng=random.Random(20261104)
    names=[str(i) for i in range(200)]+['日本語','🙂','A','a']
    for _ in range(5):
        rng.shuffle(names)
        for limit in (0,1,10,100,300):
            with patch.object(yourself.os,'scandir',return_value=Entries(names)):
                result=yourself.directory_summary(tmp_path,sample_size=limit)
            assert result['sample']==sorted(names)[:limit]
            assert result['counts']=={'files':len(names),'directories':0,'symlinks':0,'other':0}
            assert result['errors']==[]
