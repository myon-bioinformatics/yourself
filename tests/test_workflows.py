"""CI workflow, vendor lock and native pytest evidence contracts."""

import json, os, re, shutil, subprocess, sys
from pathlib import Path

import pytest


from scripts.yourself_support import load_vendored


fleet = load_vendored("yourself_fleet_check", "vendor/fleet_check.py")
xprobe = load_vendored("yourself_xprobe", "vendor/xprobe.py")
parse_xml_element = load_vendored("yourself_xml_structure", "vendor/xml_structure.py").parse_xml_element
_cli_args = load_vendored("yourself_cli_args", "vendor/cli_args.py")
build_env = _cli_args.build_env
pytest_command = _cli_args.pytest_command
run_command = _cli_args.run_command

ROOT = Path(__file__).resolve().parents[1]


def _workflow(name):
    """Parsed .github/workflows/<name>; PyYAML is imported here, so this module imports without it."""
    import yaml
    return yaml.load((ROOT / '.github/workflows' / name).read_text(encoding='utf-8'), Loader=yaml.BaseLoader)


# ── workflow matrices and the supported Python floor ──────────────────────────────────────────


def _daily_routine_json(expression, *, matrix=False):
    condition = r"github\.event_name == 'schedule' && github\.event\.schedule == '51 21 \* \* \*'"
    choices = condition + r" && '([^']+)' \|\| '([^']+)'"
    if matrix:
        choices = r"fromJSON\(" + choices + r"\)"
    match = re.fullmatch(r"\$\{\{ " + choices + r" \}\}", expression)
    assert match is not None
    return tuple(map(json.loads, match.groups()))


def test_runtime_floor_is_python312_on_every_runner_os():
    workflow = _workflow('ci.yml')
    runtime = workflow['jobs']['runtime']
    assert runtime['runs-on'] == "${{ matrix.os }}"
    matrix = runtime['strategy']['matrix']
    assert matrix['python'] == ['3.12']
    assert matrix['os'] == ['ubuntu-latest', 'windows-latest', 'macos-latest']
    # 🗓 the older-Python lanes are daily only; pushes rely on pytest 3.15 and the 3.12 SHA comparison
    assert runtime['if'] == workflow['jobs']['tls-release-check']['if'] == "github.event.schedule == '51 21 * * *'"
    assert workflow['permissions'] == {'contents': 'read'}
    assert runtime['steps'][-1]['run'].splitlines() == [
        'python -S -m unittest discover -s tests -p test_core.py -v',
    ]
    assert 'continue-on-error' not in runtime


def test_consolidated_runtime_schedule_and_tls_evidence_are_preserved():
    workflow = _workflow('ci.yml')
    assert workflow['on']['schedule'] == [{'cron': '51 21 * * *'}, {'cron': '51 0-20,22-23 * * *'}]
    jobs = workflow['jobs']
    assert jobs['changes']['if'] == "github.event_name != 'schedule'"
    assert jobs['follow-main']['if'] == "github.event_name == 'schedule'"
    assert jobs['follow-main']['permissions'] == {'contents': 'write'}
    tls = jobs['tls-release-check']
    assert tls['strategy']['matrix']['python'] == ['3.12', '3.15']
    assert tls['runs-on'] == 'ubuntu-24.04'
    assert any('tests/test_tls_sequence.py' in step.get('run', '') for step in tls['steps'])
    handoff = jobs['runtime-log-handoff']
    assert handoff['needs'] == ['changes', 'runtime', 'tls-release-check', 'python-result-parity', 'follow-main']
    assert handoff['with']['log-only'] == 'true'
    assert handoff['with']['producer-failed'] == "${{ contains(needs.*.result, 'failure') }}"
    assert handoff['permissions'] == {'contents': 'read', 'actions': 'read'}
    assert jobs['actionlint']['with'] == {'enforce-rfp': 'true'}


def test_runtime_and_lock_metadata_share_the_supported_floor():
    import tomllib

    assert fleet.python_floor(ROOT, workflow='ci.yml') == ('3.12', ['3.12'])
    project = tomllib.loads((ROOT / 'pyproject.toml').read_text(encoding='utf-8'))
    assert project['project']['dependencies'] == []


def test_ci_matrix_reports_and_documentation_stay_aligned():
    workflow = _workflow('ci.yml')
    matrix = workflow['jobs']['test']['strategy']['matrix']
    assert matrix['python'] == ['3.15']
    scheduled_os, routine_os = _daily_routine_json(matrix['os'], matrix=True)
    assert scheduled_os == ['macos-latest']
    assert routine_os == ['ubuntu-latest', 'windows-latest']
    assert workflow['jobs']['test']['if'] == "${{ !cancelled() && (needs.changes.outputs.product_changed == 'true' || (github.event_name == 'schedule' && github.event.schedule == '51 21 * * *')) }}"
    collector = workflow['jobs']['failure-identity']
    assert collector['needs'] == ['changes', 'resolve-vendor', 'test', 'actionlint']
    assert collector['if'] == "${{ !cancelled() && (needs.changes.outputs.product_changed == 'true' || (github.event_name == 'schedule' && github.event.schedule == '51 21 * * *') || contains(needs.*.result, 'failure')) }}"
    assert collector['with']['producer-failed'] == "${{ contains(needs.*.result, 'failure') }}"
    assert collector['permissions'] == {'contents': 'read', 'actions': 'read'}
    inventories = _daily_routine_json(collector['with']['expected-reports'])
    for platforms, reports in zip((scheduled_os, routine_os), inventories, strict=True):
        assert reports == [
            f"test-report-{os_name}-py{version}/junit.xml"
            for os_name in platforms for version in matrix['python']
        ]
    assert collector['with']['transport-artifacts'] == "${{ github.event_name != 'schedule' && needs.test.result != 'skipped' && '[\"runner-fingerprint-ubuntu-py3.15/runner-fingerprint.json\"]' || '[]' }}"
    readme = (ROOT / 'README.md').read_text(encoding='utf-8')
    assert 'The daily full schedule runs the Python 3.12 runtime and TLS lanes and Python 3.15 coverage on macOS' in readme
    steps = workflow['jobs']['test']['steps']
    assert not any('runner_fingerprint_mutations.py' in s.get('run', '') for s in steps)
    receipt = next(s for s in steps if s.get('name') == 'Preserve runner fingerprint artifact')
    assert receipt['with']['name'] == 'runner-fingerprint-ubuntu-py3.15'

    parity_job = workflow['jobs']['python-result-parity']
    assert parity_job['needs'] == 'changes'
    assert parity_job['if'] == "${{ !cancelled() && ((github.event_name == 'schedule' || github.event_name == 'push' || (github.event_name == 'pull_request' && (needs.changes.result != 'success' || needs.changes.outputs.product_changed != 'false' || needs.changes.outputs.workflow_changed != 'false')))) && github.event.schedule != '51 0-20,22-23 * * *' }}"
    parity = parity_job['steps'][-1]
    assert parity['uses'] == 'myon-bioinformatics/myon-bioinformatics/.github/actions/compare-python-results@main'
    assert parity['with']['candidate-versions'].split() == ['3.12']
    case = json.loads(parity['with']['case'])
    assert case == {'script': 'scripts/python_parity_fixture.py', 'args': []}
    assert (ROOT / case['script']).is_file()


def test_setup_uv_activates_each_requested_python_without_cache():
    for filename, job_id, requested in [
        ('ci.yml', 'resolve-vendor', '3.15'),
        ('ci.yml', 'test', '${{ matrix.python }}'),
        ('ci.yml', 'runtime', '${{ matrix.python }}'),
    ]:
        job = fleet.workflow_job(ROOT, job_id, filename, setup='astral-sh/setup-uv@', inputs=(
            f'python-version: "{requested}"', 'activate-environment: true', 'enable-cache: true',
            "save-cache: ${{ github.event_name == 'push' && github.ref == 'refs/heads/main' }}",  # only main writes
            'prune-cache: true'))
        assert 'actions/setup-python@' not in job
        if job_id == 'test':
            sync = next(step for step in _workflow(filename)['jobs'][job_id]['steps']
                        if step.get('name') == 'Sync locked development environment')
            assert sync['run'].strip() == 'uv sync --locked'


# ── canonical vendor evidence staging against real locked bytes ───────────────────────────────

@pytest.mark.skipif(not (ROOT / '.vendor-sync-tools/tools/vendor_stage.py').is_file(),
                    reason='requires the workflow full-SHA parent checkout')
def test_vendor_staging_workflow_payload_and_fail_closed():
    assert len(fleet.vendor_staging(ROOT)) == 2


# ── vendor lock provenance, vendor CI wiring, native pytest evidence ──────────────────────────

def test_vendor_lock_provenance():
    # Every row: full-SHA ref == commit, checked-in bytes match blob_sha and sha256; no unlisted row of these repositories.
    fleet.check_lock(ROOT, sources={
        'vendor/xprobe_pytest.py': ('myon-bioinformatics/xprobe', 'scripts/xprobe_pytest.py'),
        'vendor/xprobe.py': ('myon-bioinformatics/xprobe', 'xprobe.py'),
        'vendor/xprobe-LICENSE': ('myon-bioinformatics/xprobe', 'LICENSE'),
        'vendor/xml_structure.py': ('myon-bioinformatics/Ironmate', 'ironlib/xml_structure.py'),
        'vendor/Ironmate-LICENSE': ('myon-bioinformatics/Ironmate', 'LICENSE'),
        'docs/direct-runtime.md': ('myon-bioinformatics/xprobe', 'docs/direct-runtime.md'),
        'vendor/cli_args.py': ('myon-bioinformatics/cli_args', 'cli_args.py'),
        'vendor/cli_args-LICENSE': ('myon-bioinformatics/cli_args', 'LICENSE'),
    })
    assert Path(xprobe.__file__).resolve() == ROOT / 'vendor/xprobe.py'
    # Unused enrollment-only copies must not be restored by the local lock.
    retired = {'vendor/gh_identity.py', 'vendor/gh_identity-LICENSE'}
    lock = json.loads((ROOT / 'vendor.lock.json').read_text(encoding='utf-8'))
    assert retired.isdisjoint(row['destination'] for row in lock['files'])
    assert not any((ROOT / path).exists() for path in retired)


def test_public_vendor_ci_updates_without_repository_writes():
    ci = _workflow('ci.yml')
    jobs = ci['jobs']
    resolve = jobs['resolve-vendor']['steps']
    test = jobs['test']['steps']
    assert not any(s.get('name') == 'Update public vendor files for this run' for s in resolve)
    dispatch = ci.get('on', {}).get('workflow_dispatch')
    assert dispatch is None or not (isinstance(dispatch, dict) and 'vendor-mode' in dispatch.get('inputs', {}))
    # ⏱ test starts with resolve-vendor instead of waiting for it: it reads no output or artifact of it
    assert jobs['test']['needs'] == 'changes'
    assert 'needs.resolve-vendor' not in json.dumps(jobs['test'])
    # The ordinary scope still starts both jobs; daily Mac verifies its checked-in lock independently.
    assert jobs['resolve-vendor']['if'] == "needs.changes.outputs.product_changed == 'true'"
    assert {'resolve-vendor', 'test'} <= set(jobs['failure-identity']['needs'])
    assert jobs['resolve-vendor']['needs'] == 'changes'
    assert jobs['test']['if'] == "${{ !cancelled() && (needs.changes.outputs.product_changed == 'true' || (github.event_name == 'schedule' && github.event.schedule == '51 21 * * *')) }}"
    assert not any('vendor_sync.py promote' in s.get('run', '') for steps in (resolve, test) for s in steps)
    assert not any('vendor_sync.py update' in s.get('run', '') for steps in (resolve, test) for s in steps)
    assert [s['run'] for s in resolve if 'vendor_sync.py' in s.get('run', '')] == [
        'python -S .vendor-sync-tools/tools/vendor_sync.py recreate --manifest vendor.lock.json']
    assert not any('vendor_sync.py materialize' in s.get('run', '') for s in resolve)
    assert not any(s.get('uses', '').startswith('actions/download-artifact@') for s in test)
    verify = next(i for i,s in enumerate(test) if s.get('name') == 'Verify locked vendor files offline')
    run_tests = next(i for i,s in enumerate(test) if s.get('name') == 'Test with branch coverage')
    assert verify < run_tests
    assert next(s for s in resolve if s.get('name') == 'Preserve resolved vendor snapshot')['with']['name'] == 'vendor-snapshot'
    assert 'vendor_sync.py check' in test[verify]['run']
    assert all('vendor_sync.py promote' not in s.get('run', '') for s in test)
    for steps, name in ((resolve, 'Preserve resolved vendor snapshot'), (test, 'Preserve vendor lock used by this run')):
        upload = next(s for s in steps if s.get('name') == name)
        assert upload['if'] == 'always()'
        assert upload['with']['if-no-files-found'] == 'error'
        assert upload['with']['path'].startswith('build/vendor-evidence-')
    pins = [s['with']['ref'] for steps in (resolve, test) for s in steps
            if s.get('with', {}).get('repository') == 'myon-bioinformatics/myon-bioinformatics']
    assert len(pins) == 2 and len(set(pins)) == 1
    # 🔁 own sources follow main: the parent checkout ref is main
    assert ci['permissions'] == {'contents': 'read'}
    for steps in (resolve, test):
        assert all(s['with']['persist-credentials'] == 'false' for s in steps if s.get('uses','').startswith('actions/checkout@'))
    text = (ROOT / '.github/workflows/ci.yml').read_text(encoding='utf-8')
    assert not any(word in text for word in ('enroll-ghi', 'vendor/gh_identity.py', 'vendor-enrollment.json'))
    assert not any(word in text for word in ('VENDOR_UPDATE_TOKEN', 'VENDOR_UPDATES_ENABLED', 'GH_TOKEN', 'git push', 'git commit', 'gh pr', 'continue-on-error'))


def _assert_sentinel_gate(text):
    # 🐺 Err-o-RoadRunner watches the Linux suite run; 🎭 NagoyAction gates the declared propositions on its observation.
    import yaml
    job = yaml.load(text, Loader=yaml.BaseLoader)['jobs']['test']
    steps = job['steps']
    deps, facts = 'build/sentinel-deps', 'build/sentinel/sentinel-facts.json'
    # 🧵 Windows runs pytest-xdist; the xprobe adapter is serial-only, so its JSONL stays on Linux and macOS.
    suite = ("python -m pytest ${{ matrix.os == 'windows-latest' && '-n auto' || '-p vendor.xprobe_pytest"
             " --xprobe-jsonl=reports/pytest-events.jsonl --xprobe-repository=myon-bioinformatics/yourself' }}"
             ' --cov=yourself --cov-branch --cov-report=term-missing'
             ' --cov-fail-under=90 --junitxml=reports/junit.xml')
    observed = "${{ !cancelled() && hashFiles('build/sentinel/sentinel-facts.json') != '' }}"
    run = next(i for i, s in enumerate(steps) if s.get('name') == 'Test with branch coverage')
    # Linux only (/proc facts are unknown elsewhere); default --exit-mode child: the step's exit code is pytest's.
    assert steps[run]['run'] == (
        "${{ matrix.os == 'ubuntu-latest' && 'python -S " + deps + "/erroroadrunner/erroroadrunner.py run --timeout 300 --summary"
        " --junit reports/junit.xml --report-json build/sentinel/sentinel.json --facts-json " + facts +
        ' --require "finishes=timed_out == false" --require "not_hung=hung == false"'
        ' --expect "keeps_talking=longest_silence_seconds < 120" --\' || \'\' }} ' + suite)
    assert steps[run]['env'] == {'FAILURE_EVIDENCE_DIR': 'controlled-failure'} and 'if' not in steps[run] and 'shell' not in steps[run]
    # 🤝 The parent's shared action runs the role-report and keeps the observation even when the gate fails; its own
    # contents (provider files, gate arguments, upload settings) are fixed by the parent's tests. No path/observation
    # override: its defaults are the build/sentinel-deps and build/sentinel the wrapped command uses above.
    shared = 'myon-bioinformatics/myon-bioinformatics/.github/actions/sentinel@main'
    gate, report = steps[run + 1:run + 3]
    assert gate == {'name': 'Gate and preserve the suite observation', 'if': observed, 'uses': shared, 'with': {
        'stage': 'gate',
        'scope': '${{ github.run_id }}/attempt-${{ github.run_attempt }}/${{ matrix.os }}-py${{ matrix.python }}',
        # Not test-report-*: the collector's expected reports and artifact pattern stay exact.
        'artifact': 'sentinel-${{ matrix.os }}-py${{ matrix.python }}'}}
    assert report['name'] == 'Preserve test report (including failed tests)' and report['if'] == 'always()'
    assert report['with']['name'] == 'test-report-${{ matrix.os }}-py${{ matrix.python }}' and report['with']['path'] == 'reports/'
    # 🔁 own sources follow main: one fetch, before the wrapped command, on the lane that is wrapped
    assert [s for s in steps if s.get('uses', '').split('@')[0].endswith('/.github/actions/sentinel')] == [
        {'name': 'Fetch the sentinel and its gate providers', 'if': "matrix.os == 'ubuntu-latest'", 'uses': shared,
         'with': {'stage': 'fetch'}}, gate]
    assert steps.index(gate) == run + 1 and any(s.get('with') == {'stage': 'fetch'} for s in steps[:run])
    assert job['timeout-minutes'] == '10'


def test_linux_suite_runs_under_the_sentinel_and_its_propositions_gate_the_job():
    text = (ROOT / '.github/workflows/ci.yml').read_text(encoding='utf-8')
    _assert_sentinel_gate(text)
    assert 'build/' in (ROOT / '.gitignore').read_text(encoding='utf-8').splitlines()
    assert _workflow('ci.yml')['jobs']['failure-identity']['with']['artifact-pattern'] == 'test-report-*'
    gate_if = ("      - name: Gate and preserve the suite observation\n"
               "        if: ${{ !cancelled() && hashFiles('build/sentinel/sentinel-facts.json') != '' }}")
    fetch = ("        uses: myon-bioinformatics/myon-bioinformatics/.github/actions/sentinel@main\n"
             "        with:\n          stage: fetch\n")
    for old, new in (
            (' --require "not_hung=hung == false"', ''),
            ('run --timeout 300 --summary', 'run --timeout 300 --summary --exit-mode signal'),
            ("matrix.os == 'ubuntu-latest' && 'python -S", "matrix.os != 'macos-latest' && 'python -S"),
            (gate_if, gate_if + "\n        continue-on-error: true"),
            (gate_if, gate_if.replace('!cancelled() && ', '')),
            ('          stage: gate\n', '          stage: gate\n          observation: build/other\n'),
            ('          stage: gate\n', '          stage: fetch\n'),
            ('artifact: sentinel-${{ matrix.os }}', 'artifact: test-report-sentinel-${{ matrix.os }}'),
            ('/attempt-${{ github.run_attempt }}/', '/'),
            ('--cov-fail-under=90 --junitxml=reports/junit.xml\n', '--cov-fail-under=90 --junitxml=reports/junit.xml || true\n'),
            (fetch, fetch + "          path: build/elsewhere\n"),
            (fetch, fetch.replace('@main', '@v1')),
            ("        if: matrix.os == 'ubuntu-latest'\n" + fetch, fetch)):
        mutated = text.replace(old, new)
        assert mutated != text, old
        with pytest.raises(AssertionError):
            _assert_sentinel_gate(mutated)


def test_git_checkout_retains_locked_bytes_with_autocrlf(tmp_path):
    # Exercise Windows-style checkout conversion, particularly LICENSE files.
    subprocess.run(['git', 'init', str(tmp_path)], check=True, capture_output=True)
    subprocess.run(['git', '-C', str(tmp_path), 'config', 'core.autocrlf', 'true'], check=True)
    shutil.copyfile(ROOT / '.gitattributes', tmp_path / '.gitattributes')
    lock = json.loads((ROOT / 'vendor.lock.json').read_text(encoding='utf-8'))
    files = [entry['destination'] for entry in lock['files']]
    for relative in files:
        path = tmp_path / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(ROOT / relative, path)
    subprocess.run(['git', '-C', str(tmp_path), 'add', '--', '.gitattributes', *files], check=True, capture_output=True)
    for relative in files:
        (tmp_path / relative).unlink()
    subprocess.run(['git', '-C', str(tmp_path), 'checkout', '--', *files], check=True, capture_output=True)
    assert all((tmp_path / relative).read_bytes() == (ROOT / relative).read_bytes() for relative in files)


@pytest.mark.parametrize("junit", [False, True])
def test_native_failure_evidence(tmp_path, junit):
    suite = tmp_path / 'test_sample.py'
    suite.write_text('''import pytest
import sys
import yourself
# All private values below are dummy sentinels.
@pytest.mark.parametrize('expected', ['private_parameter_one', 'private_parameter_two'])
def test_failure(expected):
    print('private_stdout')
    print('private_stderr', file=sys.stderr)
    assert yourself.to_json({'ok': True}) == expected, 'private diagnostic'
@pytest.mark.xfail(reason="private reason")
def test_known_gap():
    assert False
@pytest.mark.xfail(strict=True)
def test_unexpected_pass():
    pass
@pytest.fixture
def resource():
    yield
    raise RuntimeError("private teardown")
def test_cleanup(resource):
    pass
@pytest.fixture
def broken_setup():
    assert yourself.to_json({'ok': True}) == 'private_setup'
def test_setup(broken_setup): pass
def test_pass():
    assert 'true' in yourself.to_json({'ok': True})
@pytest.mark.skip(reason='private_skip')
def test_skip(): pass''', encoding='utf-8')
    destination = tmp_path / 'events.jsonl'
    env = build_env({'PYTHONPATH': str(ROOT), 'PYTEST_DISABLE_PLUGIN_AUTOLOAD': '1'})
    for name in list(env):  # the controlled child is neither an xdist worker nor a coverage run
        if name == 'PYTEST_ADDOPTS' or name.startswith(('PYTEST_XDIST_', 'COV_CORE_', 'COVERAGE_')):
            env.pop(name)
    (tmp_path / "conftest.py").write_text(
        "from scripts.yourself_support import load_vendored\n"
        'load_vendored("yourself_xprobe_pytest", "vendor/xprobe_pytest.py")\n'
        'pytest_plugins = ["yourself_xprobe_pytest"]\n',
        encoding="utf-8")
    # Anchor pytest's config and ancestor collection to this child's workspace.
    config = tmp_path / 'pytest.ini'
    config.write_text('[pytest]\n', encoding='utf-8')
    result = run_command(pytest_command([str(suite)], extra=[
        '-c', str(config), '--rootdir=' + str(tmp_path), '--confcutdir=' + str(tmp_path),
        '--xprobe-jsonl=' + str(destination), '--xprobe-repository=myon-bioinformatics/yourself',
        '--xprobe-run-id=controlled-child',
        *(['--junitxml=' + str(tmp_path / 'junit.xml'), '-o', 'junit_logging=all'] if junit else []),
    ]), cwd=tmp_path, env=env, timeout=30)
    # Save available raw evidence before importer/receipt/assertion failures.
    evidence = None
    target = os.environ.get('FAILURE_EVIDENCE_DIR') if junit else None
    if target:
        evidence = Path(target)
        evidence.mkdir(parents=True)
        (evidence / 'child-exit.json').write_text(
            json.dumps({'returncode': result.returncode}) + '\n', encoding='utf-8')
        for name in ('events.jsonl', 'junit.xml'):
            if (tmp_path / name).exists():
                shutil.copyfile(tmp_path / name, evidence / name)
    if result.returncode != 1:
        # pytest's assertion repr truncates a stdout/stderr tuple and can hide collection errors.
        pytest.fail(
            f"controlled pytest exited {result.returncode}; expected test-failure exit 1\n"
            f"stdout (tail):\n{result.stdout[-6000:]}\n"
            f"stderr (tail):\n{result.stderr[-2000:]}",
            pytrace=False,
        )
    if junit:
        raw = (tmp_path / 'junit.xml').read_bytes()
        root = parse_xml_element(raw, max_bytes=1_000_000)
        xml = raw.decode('utf-8')  # Original redaction sentinels only.
        report = xprobe.cases_from_junit(root, repository='myon-bioinformatics/yourself',
                                       report_id='controlled-child')
        compact = xprobe.corpus_to_json(report['cases'], jsonl=True)
        if evidence is not None:
            (evidence / 'failures.jsonl').write_text(compact, encoding='utf-8')
    text = destination.read_text(encoding='utf-8')
    receipt = xprobe.pytest_receipt(text, expected_context={
        'repository': 'myon-bioinformatics/yourself', 'commit_sha': None,
        'report_id': 'controlled-child'})
    if evidence is not None:
        (evidence / 'receipt.json').write_text(
            json.dumps(receipt, sort_keys=True, indent=2) + '\n', encoding='utf-8')
    assert receipt['exitstatus'] == 1
    assert receipt['phase_counts'] == {
        'setup': {'passed': 6, 'skipped': 1, 'error': 1},
        'call': {'failed': 2, 'passed': 2, 'xfail': 1, 'xpass_strict': 1},
        'teardown': {'passed': 7, 'error': 1}}
    assert 'private' not in text
    rows = [json.loads(line) for line in text.splitlines()]
    phase_nodes = [r['value']['node'] for r in rows if 'phase' in r['value']]
    assert phase_nodes and all(node.startswith('test_sample.py::') for node in phase_nodes)
    if junit:
        native = sorted((r['value']['node'].split('::')[-1],
                         'failure' if r['value']['phase'] == 'call' else 'error')
                        for r in rows if r['value'].get('outcome') in
                        {'failed', 'error', 'xpass_strict'})
        identities = sorted((r['value']['test'], r['value']['kind']) for r in report['cases'])
        assert not report['truncated']
        assert all(r['value']['class'] == 'test_sample' for r in report['cases'])
        assert native == identities == [
            ('test_cleanup', 'error'), ('test_failure', 'failure'),
            ('test_failure', 'failure'), ('test_setup', 'error'),
            ('test_unexpected_pass', 'failure')], repr(identities)
        assert all(r['context'] == receipt['context'] for r in report['cases'])
        assert all(value in xml for value in (
            'private_parameter_one', 'private_parameter_two', 'private diagnostic',
            'private_stdout', 'private_stderr', 'private_setup', 'private teardown'))
        assert 'private' not in compact


def _isolated_observer(script, paths, sink):
    """relocation_probe observer: run script on the placed copies of paths in an isolated cwd; keep its JSON in sink."""
    def observe(workspace, placements):
        cwd = workspace / "isolated-cwd"
        cwd.mkdir()
        env = {name: os.environ[name] for name in ("SYSTEMROOT", "WINDIR")
               if name in os.environ}
        env.update({name: str(cwd) for name in ("TMP", "TEMP", "TMPDIR")})
        result = _cli_args.run_command_bytes(
            _cli_args.Command((sys.executable, "-I", "-S", "-B", "-c", script,
                               *(str(placements[path]) for path in paths))),
            cwd=cwd, env=env, timeout=20, max_output_bytes=16384)
        assert result.returncode == 0 and result.stderr == b"", result.stderr
        sink.append(json.loads(result.stdout))
        return result.stdout
    return observe


def test_single_git_observation_survives_source_and_private_name_relocation():
    # Synthetic Git inputs, actual copied CLI source, no host or network probes.
    source = ROOT / "yourself.py"
    original = source.read_bytes()
    script = """
import contextlib
import io
import json
from pathlib import Path
import runpy
import sys
from types import SimpleNamespace

api = runpy.run_path(sys.argv[1], run_name=Path(sys.argv[1]).stem)
main = api["main"]
scope = main.__globals__
scope.update(collect=lambda **kwargs: {"os": {"system": "synthetic"}},
             workspace_facts=lambda path: {"errors": []},
             platform=SimpleNamespace(),
             session_facts=lambda: None, resource_facts=lambda: None,
             version_pins=lambda path: {}, python_packages=lambda: {})
observations = []
for version, status in (("2.37.1", "measured"), ("2.38.0", "measured"),
                        (None, "not_found"), (None, "timeout")):
    calls = []
    runtime_calls = []
    row = {"name": "git", "version": version, "status": status,
           "available": status != "not_found"}
    def inventory(names=None, **kwargs):
        calls.append([names, kwargs["versions"]])
        return [row]
    def runtime(*, versions):
        runtime_calls.append(versions)
        assert not versions
        return {"git": None}
    scope.update(command_inventory=inventory, runtime_facts=runtime)
    stream = io.StringIO()
    with contextlib.redirect_stdout(stream):
        code = main(["--directory", ".", "--no-network", "--no-probes",
                     "--versions", "--format", "json"])
    report = json.loads(stream.getvalue())
    assert report["commands"] == [row]
    assert Path(report["cwd"]) == Path.cwd()
    observations.append({"git": report["runtimes"]["git"], "code": code,
                         "inventory_calls": calls, "runtime_calls": runtime_calls})
print(json.dumps(observations, sort_keys=True))
"""
    observations = []
    report = xprobe.relocation_probe(
        ROOT, {"yourself.py": "moved/renamed_observer.py"},
        observe=_isolated_observer(script, ("yourself.py",), observations),
        python_renames={"yourself.py": {"_git_runtime_fact": "_git_runtime_fact_probe"}})
    assert report["status"] == "pass" and report["candidate_attempted"], report
    assert report["mutation_plan"]["relative_paths_changed"] == 1
    assert report["mutation_plan"]["contents_changed"] == 1
    assert len(observations) == 2 and observations[0] == observations[1]
    expected = [
        {"git": {"version": version, "status": status,
                 "merge_tree_write_tree": capability}, "code": code,
         "inventory_calls": [[None, True]], "runtime_calls": [False]}
        for version, status, capability, code in (
            ("2.37.1", "measured", False, 0), ("2.38.0", "measured", True, 0),
            (None, "not_found", None, 0), (None, "timeout", None, 2))
    ]
    assert observations[0] == expected
    assert source.read_bytes() == original

@pytest.mark.parametrize("raw", [
    b"<testsuite>",
    b"<!DOCTYPE testsuite><testsuite/>",
    b"<testsuite>\xff</testsuite>",
    b"<testsuite>" + b" " * 1_000_000 + b"</testsuite>",
], ids=["malformed", "doctype", "invalid-utf8", "over-byte-limit"])
def test_junit_xml_rejects_invalid_or_oversized_input(raw):
    with pytest.raises(ValueError):
        parse_xml_element(raw, max_bytes=1_000_000)


def test_junit_providers_survive_relocation():
    sources = {
        "vendor/xprobe.py": "moved folder/renamed_probe.py",
        "vendor/xml_structure.py": "moved folder/renamed_xml.py",
    }
    originals = {path: (ROOT / path).read_bytes() for path in sources}
    script = """
import json, runpy, sys
probe = runpy.run_path(sys.argv[1])
parse = runpy.run_path(sys.argv[2])["parse_xml_element"]
raw = b'<testsuite><testcase classname="sample" name="broken"><failure/></testcase></testsuite>'
root = parse(raw, max_bytes=1_000_000)
report = probe["cases_from_junit"](root)
assert not report["truncated"]
try:
    probe["cases_from_junit"](raw.decode("utf-8"))
except (ValueError, TypeError):
    pass
else:
    raise AssertionError("retired text input accepted")
print(json.dumps([(c["value"]["class"], c["value"]["test"], c["value"]["kind"])
                  for c in report["cases"]]))
"""
    observed = []
    receipt = xprobe.relocation_probe(ROOT, sources, observe=_isolated_observer(script, sources, observed))
    assert receipt["status"] == "pass" and receipt["candidate_attempted"], receipt
    assert receipt["mutation_plan"]["relative_paths_changed"] == 2
    assert observed == [[["sample", "broken", "failure"]]] * 2
    assert all((ROOT / path).read_bytes() == original for path, original in originals.items())
