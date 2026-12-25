<p align="center"><img src="https://myon-bioinformatics.github.io/yourself/icon.png" width="200" alt="yourself"></p>

# yourself

Single-file, standard-library Python tool for read-only inspection of host, OS, and runtime facts. Produces concise, copyable environment reports for troubleshooting and AI context.

📘 [利用ガイド / Usage guide](https://myon-bioinformatics.github.io/yourself/) (GitHub Pages)

[Performance evidence](#bounded-directory-sample-insertion)

## Concept overview

![Host and optional directory facts pass through read-only collection and diagnosis to text, Markdown, or JSON reports.](docs/images/repository-concept.png)

Read-only host and runtime observations are formatted as text, Markdown, or JSON for troubleshooting and assistant context. Optional observation scopes and fixed probes are described below.

The panel’s hostname-default note applies to `collect()`. The no-argument CLI includes hostname and network facts; `--no-network` omits that block, while `--minimal` keeps only OS/Python observations.

### Challenges, roles, and outcomes

![Challenges, roles, and outcomes for environment observation, diagnosis, and text, Markdown, or JSON reports.](docs/images/repository-concept-v2.png)

Complementary view of observation, diagnosis, and report output. The panel’s “recommendations” wording is conceptual: `diagnose()` reports facts, not recommendations or a complete dependency/configuration inventory. The hostname/network disclosure notes above still apply.

## Design

The canonical artifact is `yourself.py`: copy it to `vendor/yourself.py` without pip or supporting modules. Like `markdown` and `ascii_artist`, it provides functions, `__all__`, and `__version__`; import is inert. A thin guarded main delegates to existing APIs. The advanced CLI remains in `scripts/yourself_cli.py`.

The standard-library runtime supports Python 3.12+. CI uses Python 3.15 for the full contributor suite. See [Runtime and development Python policy](#runtime-and-development-python-policy).
✅ 3.12 confirmed by SHA comparison / 🧪 built and tested on the newest 3.x / ⭐ recommended: the newest 3.x.

## Public API

| Function | Contract |
| --- | --- |
| `collect(...)` | OS and Python runtime observations; optional host name and immediate directory summary. |
| `process_facts(pid=None)` | Read-only PID, current-process PPID, and POSIX PGID/SID observations with independent error/unsupported records. |
| `process_usage(scope="self")` | One OS getrusage snapshot of cumulative CPU seconds and lifetime peak RSS for self or waited children; independent measured/unknown fields and reasons. No concurrent process-tree total or elapsed time. Linux/WSL and macOS RSS units normalized; CPU requires the resource module. |
| `process_peak_rss(scope="self")` | OS-reported peak RSS in bytes for the current process or waited children; Linux/WSL and macOS units normalized, unsupported platforms (including Windows) or failed reads explicitly unmeasured. Not current RSS, Python allocation peak, or aggregate concurrent memory. |
| `process_resident_rss(pid=None, proc_root="/proc")` | Bounded read of Linux/WSL VmRSS for self or an explicit PID; returns bytes or an explicit unmeasured reason. Other OSes are unsupported by this proc reader. Current RSS is a kernel estimate, not a peak or an aggregate; PID identity can change. |
| `process_rss_snapshot(proc_root="/proc", max_entries=32768)` | Explicit bounded Linux/WSL scan of visible PID/PPID/current RSS from one stat read per PID and one page-size observation. Reports partial/unsupported/missing separately; no names, command lines or environment data returned. Sequential samples, not atomic or a process-tree total. |
| `directory_summary(path, sample_size=10)` | Immediate file/directory/symlink/other counts, sorted bounded name sample and entry errors. |
| `directory_inventory(path, max_entries=4096, max_depth=12)` | Explicit bounded recursive inventory of relative paths, kinds, regular-file sizes and mtime_ns, including ignored files; incomplete scans retain errors and limits. |
| `to_json(facts)` | Sorted Unicode JSON, rejecting non-finite numbers. |
| `to_markdown(facts)` | Concise report with control characters and table/HTML delimiters escaped. |

```python
import yourself

facts = yourself.collect()
# Explicit process observation (no signal, no subprocess, no command-line or environment read).
process = yourself.process_facts()  # or pass an already-known positive PID
print(yourself.to_markdown(facts))
print(yourself.to_json(yourself.collect(directory=".", sample_size=5)))
# Include the hostname only when needed:
print(yourself.to_json(yourself.collect(include_host=True)))
```

## Supported / unsupported

- Read-only OS/runtime facts using stdlib APIs; no shell, network requests (except the opt-in `--reach` handshake below), package installation, service start/stop or build execution. Fixed version-only subprocesses require `versions=True` / `--versions`.
- Default directory summary is opt-in and shallow. Explicit `directory_inventory()` recursively observes a trusted, quiescent directory within entry and depth limits; it includes hidden/generated files such as `__pycache__` and `*.dist-info`, without reading file contents or link targets. Symlink/reparse-point roots are rejected by the inventory; links below it are recorded, not followed. Incomplete scans retain errors and limits; an incomplete inventory cannot establish absence. Relative paths may still be sensitive. Size/mtime differences are metadata evidence, not byte identity, an import trace, or proof of a download or cache hit.
- A sorted sample is deterministic for the same directory snapshot. Environment values can change. Filesystem races are not isolated.
- Default output omits host name and directory. Opt-in names/paths can identify a machine or project; choose what to include before sharing.
- The no-argument CLI also reports host name, local IPv4/IPv6 addresses, interfaces, the default gateway, DNS servers, container/VM hints (Docker, Podman, Kubernetes, containerd, LXC, hypervisor flag) and whether proxy variables are set. All of it comes from local files (`/proc`, `/sys`, `/etc/resolv.conf`, marker files); no packets, DNS lookups or commands. Proxy values are never printed because they can carry credentials. `--no-network` omits this block.
- No environment-variable dump, username collection, automatic recursive inventory, project inference, dependency inspection or Git identity. Repository position (repository, SHA, branch, changes) is reported by `python gh_identity.py local-position` in the [gh_identity](https://github.com/myon-bioinformatics/gh_identity) repository, not by this file, which stays dependency-free.

## One command (`python yourself.py`)

With no options, `yourself.py` prints one `key: value` line per fact, ready to paste:

```text
cwd: /work/app
user: app (uid 1000, root=false)
writable_cwd: true
shell: bash
lang: C.UTF-8
timezone: Asia/Tokyo
local_time: 2026-10-11T22:45:57+09:00
display: false (headless)
python_executable: /usr/local/bin/python3
virtualenv: false
ca_env.SSL_CERT_FILE: false
ci: CI=false GITHUB_ACTIONS=false
os: Linux 6.8.0 x86_64
os_release: ubuntu 24.04
python: CPython 3.12.3 64bit
in_container: true
container_kinds: docker
virtualized: false
hostname: 3f2a9c1d
ipv4: 172.17.0.5, 127.0.0.1
interfaces: eth0(up), lo(unknown)
default_gateway: 172.17.0.1 via eth0
dns: 127.0.0.11
proxy.HTTPS_PROXY: true
proxy.no_proxy_covers.localhost: false
cpus: 8 (usable 8, cgroup limit 2.0)
memory: 3.1 GiB available of 15.5 GiB (cgroup limit 4.0 GiB, swap 0.0 GiB)
load: 0.42 0.30 0.21
uptime: 3d 4h12m
open_files_limit: 1048576
disk_free: 41.2 GiB of 100.0 GiB
markers: pyproject.toml, Dockerfile
listening: 0.0.0.0:8080, 127.0.0.1:5432, [::1]:3000
tool.docker: true
tool.nvidia-smi: false
...
```

Tools are `true` / `false` presence (versions only with `--versions`). Each key
appears once.

Runtimes are listed without running anything. Installed versions ("global"): `uv_pythons`,
`path_pythons`, `pyenv_pythons`, `python_defaults` (pyenv global file, uv user-level pin) and
`node_installs`, e.g. `22.23.4 [prefix, active], 24.22.1 [prefix]`. Node is found from the
directory names of nvm, fnm, Volta, mise, asdf and n (and nvm-windows via `NVM_HOME`), from
unpacked installs under `/opt/node*`, `/usr/local/lib/nodejs` or Homebrew `node@*`, and from `node` on
PATH; `active` is what `node` resolves to, and the version comes from the `node_version.h` next to the
binary (`?` when it cannot be read without running node, e.g. a bare `node.exe`). Versions the
project asks for ("local"): `pin.python` and `pin.node` from `.python-version`, `.node-version`
and `.nvmrc` (nearest of the directory and five parents, `(up N)` says how far),
`.venv/pyvenv.cfg`, `requires-python`, `engines.node` and `.tool-versions` in the directory itself.
Values must look like version specs (`3.12`, `>=3.10`, `lts/*`); anything else prints `(unreadable)`.

It also **runs** a few fixed probes and reports each as `true …` or
`false (reason)`; a failure is a result (the daemon may be down, the tool may be
missing), never an error of the report:

```text
hosts.localhost: 127.0.0.1, ::1
localhost.ipv6_loopback: true
localhost.resolves_to: true ::1             localhost
docker.context: true default
docker.server: true 27.3.1
docker.networks: true bridge bridge local; host host local; none null local
docker.bridge: true 172.17.0.0/16 gw=172.17.0.1
docker.containers: true web nginx:1.27 running 0.0.0.0:8080->80/tcp
docker.images: true nginx:1.27 192MB; python:3.12-slim 124MB
gpu: false (not_installed)
```

`hosts.localhost` lists every `/etc/hosts` mapping: when it shows both
`127.0.0.1` and `::1`, a server bound only to `127.0.0.1` may not answer on
`localhost`; `listening` shows the bind address of every local TCP listener
for the same reason (`127.0.0.1:5432` is not reachable from another container,
`0.0.0.0:8080` is). `localhost.resolves_to` is the address the system resolver
gives first (`getent hosts localhost`), and `localhost.ipv6_loopback: false`
means `::1` cannot answer at all. Proxy and CA bundle variables are reported as
set/unset only; `proxy.no_proxy_covers.*` says whether `NO_PROXY` exempts
`localhost`, `127.0.0.1` and `::1` (`*`, `.localhost` and CIDR such as
`127.0.0.0/8` count) without printing its value — with a proxy set and
`false` here, requests to a local server go through the proxy.
Probes use `docker … --format '{{…}}'`, `getent hosts localhost` and `nvidia-smi --query-gpu`
with `shell=False`, 3 s each, at most 20 lines. `--no-probes` skips them. `--format json|markdown` gives the same facts in other shapes;
`--no-network` drops the network/container block; `--minimal` keeps OS/Python only.

### CI runner fingerprint (opt-in)

When a job misbehaves because of the **hosted image** (for example GitHub-hosted Ubuntu on Azure), the default report does not say which image or package set ran. `--runner-env` collects an offline `runner-fingerprint/1` snapshot for CI forensics:

```sh
python yourself.py --runner-env
python yourself.py --runner-env --runner-env-json
python yourself.py --runner-env --runner-env-dpkg-list /tmp/dpkg.txt   # Linux only
python yourself.py --runner-env --runner-env-imds                     # explicit metadata HTTP
python yourself.py --runner-env --runner-env-github-summary           # append to GITHUB_STEP_SUMMARY
```

Each invocation records a fresh UTC observation timestamp and allowlisted GitHub repository, run ID, run attempt, job and event SHA. These distinguish retries and historical artifacts; event SHA is not checkout HEAD, and job name alone does not identify a matrix shard. Consumers must collect on the same executing job, preserve matrix/checkout identity separately, and reject evidence from a different run or attempt rather than reusing old observations.

It records GitHub Actions env vars (`RUNNER_OS`, `ImageOS`, `ImageVersion`, tool-cache paths), optional `imagedata.json` (object or GitHub’s array form), OS identity (`/etc/os-release` or platform-specific), kernel/Python, a cloud guess from DMI + `/var/lib/waagent`, a `dpkg-query` package count and SHA-256 (full list only when `--runner-env-dpkg-list` is set), and tool-cache directory versions. DMI values are used only internally; output contains fixed provider labels, never raw identifiers. Object-form imagedata exposes only string-valued image, ImageOS, and ImageVersion fields. Reads stop at 2 MiB plus one overflow byte. Every probe fails soft; missing data is recorded with a reason. Instance metadata is **not** fetched unless `--runner-env-imds` is set; then `urllib.request` is used with an empty proxy map, ~1 s timeout, and only allowlisted compute fields (`osType`, `location`, `vmSize`, `sku`, `offer`, `version`)—never subscription, resource group, VM id, name, or tags. Default `python yourself.py` output is unchanged without `--runner-env`. CI on `ubuntu-latest` / Python 3.15 uploads `runner-fingerprint.json` as an artifact.

```sh
python scripts/runner_fingerprint_mutations.py
```

## Can this session reach a host? (`--reach`)

```sh
python yourself.py --reach pypi.org registry.npmjs.org cdn.jsdelivr.net github.com
# reach.pypi.org: ok (TLSv1.3) via direct 73ms
# reach.cdn.jsdelivr.net: proxy_denied (403 request blocked: no rule or allowlist entry allows host "cdn.jsdelivr.net") via proxy 289ms
```

Opt-in and the only network use in this module: for each `HOST[:PORT]` (default 443)
it opens TCP (through `HTTPS_PROXY` with `CONNECT`, unless `NO_PROXY` covers the host)
and completes a TLS handshake, then closes. No HTTP request is sent to the site and
nothing is read from it; the proxy URL and credentials are never printed. Statuses:
`ok`, `proxy_denied` (with the CONNECT status and the proxy's short reason), `dns`,
`refused`, `timeout`, `tls_error` (often a proxy CA missing from the trust store;
`SSL_CERT_FILE` is used when set), `unreachable`, `invalid_host`. Exit 0 when all are
`ok`, else 1; `--format json` gives the rows; `--reach-timeout` (default 5 s).

The default report also lists installed runtimes from directory names only: Playwright
browser builds with revisions (`playwright_chromium: full+shell`, `shell only
(--only-shell)` or `full only (--no-shell)`), uv-managed interpreters, `python3.X` on
PATH and, with `--versions`, whether git has `merge-tree --write-tree` (2.38+).

It also counts the Python packages installed for the interpreter that runs it, by who
installed them (`python_packages: 167 (debian 4, unknown 11, uv 152)`). The word comes from
each `*.dist-info/INSTALLER` (`pip`, `uv`, `conda`; `unknown` when the file is missing or
unreadable). Nothing is imported or run, but Python's installed metadata finder hooks are
consulted and must be trusted. Errors from discovery or a metadata reader are reported by
kind, mark the count partial (`[partial]`, `python_packages_errors`) and produce exit
code 2; a bad `INSTALLER` does not discard a package whose name was read. Some metadata
readers suppress filesystem errors and return no `INSTALLER` content; these are
indistinguishable from a missing file and report `unknown`. Run it under each interpreter to
compare them (`python3.13 yourself.py`, `.venv/bin/python yourself.py`).

## CLI

```sh
python scripts/yourself_cli.py
python scripts/yourself_cli.py --format json --directory . --sample-size 5
python scripts/yourself_cli.py --include-host
```

Outputs only to stdout; error diagnostics go to stderr. Exit code 0 = successful observations, 2 = invalid input or directory errors. No report file is written automatically.

## Running from Node.js (`vendor/py_launch.cjs`)

On Node 26+, `node vendor/py_launch.cjs --env-var YOURSELF_PYTHON -- yourself.py [args...]` runs `yourself.py` with the same arguments, stdout/stderr and exit code. There is no per-tool wrapper: the parent repository `myon-bioinformatics`'s shared launcher (locked in `vendor.lock.json`) is called directly. It never launches Node from Node and does not use `shell: true`. `YOURSELF_PYTHON` chooses the interpreter (without `--env-var` the launcher uses `PYTHON`, then `python3`, `python`). Python runs with `-S`, as `yourself.py` needs no site-packages. A Node older than 26 or a Python that cannot be launched exits 2 with a one-line message.

```bash
node vendor/py_launch.cjs --env-var YOURSELF_PYTHON -- yourself.py --minimal --no-network --no-probes --format json
YOURSELF_PYTHON=/usr/bin/python3 node vendor/py_launch.cjs --env-var YOURSELF_PYTHON -- yourself.py --help
```

Tests: `NODE=/path/to/node26 uv run pytest tests/test_fleet.py` (Node tests are skipped when Node 26+ is not found).

## Tests

```sh
uv run pytest --cov=yourself --cov-branch --cov-report=term-missing --cov-fail-under=90
```

| File | Purpose |
| --- | --- |
| `tests/test_core.py` | `collect`, `directory_summary`, `to_json` / `to_markdown`, `diagnose`, `command_inventory`, `workspace_facts`, `listener_ports`; its `unittest` classes are the `python -S` lane |
| `tests/test_cli.py` | `python yourself.py` (also as a copied single file) and `scripts/yourself_cli.py` |
| `tests/test_host.py` | network, container / WSL, resources, session, listeners, probes, hosts / loopback, `--reach` |
| `tests/test_runtimes.py` | Node installs, version pins, bounded metadata reads, `runtime_facts`, Python package counts |
| `tests/test_runner_fingerprint.py` | `--runner-env` (mutation-checked by `scripts/runner_fingerprint_mutations.py`) |
| `tests/test_workflows.py` | CI workflows, vendor lock and native pytest evidence |
| `tests/test_fleet.py` | shared fleet contracts through `vendor/fleet_check.py` |

Tests cover host opt-in, no content reads, shallow counts/sorted sample bounds, symlinks, entry/root errors, Unicode/control-safe reports, JSON round-trip, CLI execution from another directory and independent vendoring. CI runs pytest with coverage on Python 3.15 on Ubuntu and Windows for routine changes, and confirms Python 3.12 by SHA comparison. The daily full schedule runs the Python 3.12 runtime and TLS lanes and Python 3.15 coverage on macOS against the scheduled event SHA; the hourly AGENTS-only check does not run either suite.

## Compact environment diagnosis (0.2)

The original purpose is to give Copilot/other assistants a short environment introduction, so they do not repeatedly explore the same host. `collect()` stays minimal; `diagnose()` adds measured context with explicit scope.

| API | Observation |
| --- | --- |
| `command_inventory(names=None, versions=False, environ=None)` | Presence of fixed Python/Git/Docker/Node/compiler/build/search tools, including goma/gomacc. Explicit `environ` supplies PATH for lookup and the environment for fixed version probes. |
| `workspace_facts(path)` | Immediate project-marker presence (Python/Node/Flutter/Docker/CMake/GN/goma), plus disk byte counts; no file-content reads. |
| `listener_ports()` | Linux proc TCP LISTEN ports only; no address/PID output or network connections. Other platforms explicitly report unsupported. |
| `diagnose(...)` | OS/runtime, selected distro ID/version, tools and optional workspace/listener facts. |

```python
import yourself

print(yourself.to_markdown(yourself.diagnose()))
# Caller explicitly authorizes fixed version observations and workspace scope:
print(yourself.to_json(yourself.diagnose(directory=".", versions=True)))
```

```sh
python scripts/yourself_cli.py --diagnose
python scripts/yourself_cli.py --diagnose --directory . --versions --command python --command docker
python scripts/yourself_cli.py --diagnose --ports --format json
```

Default diagnosis discovers tool presence without executing tools. `--versions` permits only the built-in fixed version argv, with `shell=False`, stdin disabled and timeout; numeric versions alone are reported. Missing tools, timeout, nonzero exit, execution error and unrecognized versions stay distinct. Command paths, environment values and raw stdout/stderr are omitted. CLI returns 2 for partial observation errors, while missing tools and intentional presence-only observations are ordinary facts.

Flutter/Dart/npm/pytest/goma/gomacc are **presence-only**, even with `--versions`, because their entry points can bootstrap or initialize state. Docker uses `docker --version` only; no daemon query or container execution. Version commands require trusted PATH binaries; a substituted executable can have arbitrary behavior. A probe captures subprocess output in memory before considering at most its first 8192 bytes for numeric version extraction; this is not an isolated runner or a hostile-output memory limit.

Workspace marker presence does not prove buildability or installed dependencies. Symlink markers are ignored. Listener observation reads Linux proc locally; Windows/macOS return `measured=false` with `unsupported_platform`, and proc permissions/partial reads remain errors. There is no port scan, remote request, package enumeration, configuration dump, service repair, Redis/Celery integration or Git-identity collection.

CI preserves job-specific JUnit artifacts even on test failure, for aggregation
by the shared xprobe importer. This module does not duplicate JUnit parsing.

## Native pytest evidence

CI also preserves native pytest JSONL for outcome exploration, including xfail
and phase errors. See [usage and provenance](docs/pytest-observations.md).

## Direct standalone use (0.3)

```sh
python yourself.py
python yourself.py --format json
python yourself.py --minimal
```

Python alone is sufficient, including `python -S /path/to/yourself.py`.
No pip, virtual environment, pytest or JUnit setup is required.

The main is only an entry/formatting layer: default calls existing
`diagnose(directory=".")` and `to_markdown`; --format json uses `to_json`;
--minimal calls `collect()`. No new main-specific diagnostic engine or
project recommendation function is introduced.

The fixed inventory combines presence-only tools for package managers, shells,
search/archive tools, languages, build tools and services (including poetry,
pdm, pixi, rye, swift, meson, winget, brew, grep, zstd and git-lfs).
Presence-only entries never execute, even with `--versions`; presence does not
prove authentication, build or service readiness. `ruff` supports the fixed,
explicit opt-in `--version` probe alongside the existing version allowlist.
Workspace detection uses one marker registry across the Python APIs and CLI.
It lists only the root's entry names and lstat-checks recognized entries, without
reading contents or following symlinks. `justfile` and `Justfile` are explicit
aliases reported once as `justfile`, even when both exist on Linux. `pixi.toml`
uses its exact official spelling; `Pixi.toml` is ignored on every OS. Other
markers also use exact registered spellings, independently of filesystem casing.
Distinct marker names remain distinct even if hardlinked. `.goma` and `.venv`
may be directories; other markers must be regular files. Listing/stat failures
are reported as errors. Session facts include the virtualenv basename, and
PATH Python discovery covers `python3.8` through `python3.15` without execution.
No test/build/browser execution, installs, repairs, environment dump or
project-content reading. Workspace markers and disk facts use existing APIs.
Import stays inert, APIs remain reusable, and existing scope/caveats apply.
Exit 2 marks invalid/partial observations; output goes to stdout only.

## Runtime and development Python policy

The standard-library runtime (`yourself.py`, vendored copies) supports Python
**3.12+**. This is the supported/tested floor, not merely the oldest interpreter
that can execute a subset of the module; use a current patch release.

`pyproject.toml` declares `requires-python = ">=3.12"` with `dependencies = []`.
Contributor tooling stays in the `dev` dependency group under the same floor.
No contributor package becomes a runtime dependency.
This policy change is limited to this repository; it does not update consumers'
vendored copies or interpreter configuration automatically.

The daily `runtime` CI job exercises behavior with `python -S` and
no site-packages (no pytest install), including the Linux `diagnose()` and direct
CLI paths with fake OS-release data, package metadata and tool discovery.
The regression rejects tool execution and real file reads. The main `CI` workflow runs locked
`uv sync` and full pytest on 3.15 with the branch coverage gate.

The Linux `python-result-parity` workflow runs one deterministic fixture on
Python 3.15 and compares its output SHA-256 with Python 3.12.
The fixture covers proxy matching and Unicode JSON and Markdown reports.
On pull requests the comparison runs when its source, fixture, or workflow
changes, or when the diff is unavailable.

```sh
# Stdlib runtime floor (matches the daily CI runtime lane)
uv python install 3.12
uv run --python 3.12 --no-sync python -S -m unittest discover -s tests -p test_core.py -v

# Locked contributor tests (Python 3.15)
uv sync --locked --python 3.15
uv run --locked pytest
```

`pyproject.toml` is the only development dependency definition (`dev` group).
Runtime `requires-python` does not raise the vendoring floor to the development
floor. CI pins `astral-sh/setup-uv` v10.3.3 by full commit SHA, installs the latest uv
and lets uv provide the interpreter through `python-version`
(`actions/setup-python` is not used). Setup actions using Node 24 require
runner 2.327.1 or newer (GitHub-hosted runners satisfy this).

### Advanced report CLI error contract

`scripts/yourself_cli.py` keeps its default Markdown format, existing flags and
successful JSON report fields. `--help` describes each option. Exit statuses are:

| Status | Meaning |
| --- | --- |
| 0 | Complete observation report |
| 1 | Execution failure (for example, permission denied) |
| 2 | Invalid arguments or rejected directory/tool request |
| 3 | Partial report: directory, workspace, listener, or command observation failed |

Previously partial reports returned 2; scripts that treated 2 as partial must now
handle 3. Missing tools and unsupported/unobservable capabilities alone retain
their existing observation semantics; they are not necessarily failures.

With `--format json` (or `--format=json`), failures emit a JSON object to stdout
and no diagnostic on stderr when stdout is writable. If output fails, exit 1
uses a fixed stderr diagnostic; a complete JSON record cannot be guaranteed on a
broken stream. Its `error` object has stable `code`, `message` and
`exit_code` fields. Codes are `invalid_input`, `execution_failed`, and
`partial_result`. A partial JSON report retains its normal fields and adds
`error`; a total failure contains `schema_version: 1` and `error`. Text errors
are one stderr line; partial Markdown remains on stdout. Parse failures honor
the last explicit format before `--`. `--help` remains human-readable.

Diagnostics use fixed messages: argument values, exception text and environment
values are not copied into errors. Normal observations still intentionally
include requested directory names and opt-in host information. Reports may
therefore need redaction before sharing. This change affects only the advanced
script; `yourself.py` remains a standalone standard-library module and its own
CLI contract is unchanged.

## Focused test discovery

Standard library only (`-S`, Python 3.12+), from the repository root; `-k` narrows to a test or class name:

```sh
python -S -m unittest discover -s tests -p test_core.py -v
python -S -m unittest discover -s tests -p test_core.py -v -k DiagnoseRuntimeTests
```

`tests/test_core.py` is the file the daily `runtime` lane runs; its pytest-style tests stay with the full pytest suite. Flag meanings, "zero tests is not a pass" and the boundary with the full pytest suite: the parent's [standard-library discovery commands](https://github.com/myon-bioinformatics/myon-bioinformatics/blob/main/docs/unittest-discovery.md).


## uv: install the single-file command

Runtime dependencies remain empty. From this repository root:

```sh
uv tool install .
yourself --help
```

Or use it once without registering a persistent command:

```sh
uvx --from 'git+https://github.com/myon-bioinformatics/yourself.git@main' yourself --help
```

For Python imports in another project, use `uv add /absolute/path/to/yourself` and
`uv run python -c 'import yourself'`. `uv tool install` uses a separate environment.
Use a reviewed full commit SHA instead of `main` when reproducibility is required.
Only `yourself.py` is installed; development dependency groups are not runtime requirements.

### Fresh environment observations

`runtime_facts(environ=..., versions=True)` observes the supplied PATH on every call, including the git version probe. A report from before a tool install or PATH change is historical evidence, not evidence that the current command can run. Reobserve after environment changes; do not treat directory names, version pins, or a cached report as executed-version proof. The current Python interpreter remains the observer's interpreter, and no environment contents or raw command output are added to the version report.


### Clock observation

`clock_facts()` observes the current host once and returns `unix_seconds`,
`observed_at_utc`, `local_time`, `timezone` (or `None` when the name is
unavailable), and `offset_minutes`. The values describe the same second.
`session_facts()` reuses this observation. Format the timestamp or feed it
to a timeline/clock renderer in the caller; no additional scheduler or
display state is supplied.

## Bounded directory sample insertion

Directory observations still count every immediate entry without following
symlinks or reading file content. The bounded sorted name sample now inserts only
eligible names with bisect rather than sorting the whole sample for every entry.
Counting/error handling, Unicode name ordering and sample-size validation remain
unchanged. No platform-specific lookup, dependency or public API change.

```sh
uv run pytest -q
python -S -m scripts.benchmark_directory_sample
```

The added regression uses fake scandir entries with shuffled ASCII/Unicode names
and limits 0/1/10/100/300, comparing with a complete sorted-name oracle. No actual
machine paths or OS-specific installations are observed by that test.

Isolated sampling on 10000 seeded shuffled names, CPython 3.12.14/Linux, one warmup
plus seven alternating timing samples: limit 10 median 2.075→0.758 ms; limit 1000
94.933→2.605 ms. Raw samples in the TOON below. This excludes
filesystem/stat costs and does not measure complete directory observation speed,
memory, build time or CI duration. Both algorithms keep bounded sample storage.

~~~toon performance-evidence
python: "3.12.14 (main, Aug 25 2026, 14:00:49) [Clang 22.1.3 ]"
seed: 20261104
names: 10000
records[2]:
  - limit: 10
    samples_ns:
      baseline[7]: 2712526,2930625,2074535,2111020,1958260,2024459,1885460
      insertion[7]: 720545,887987,769359,760515,730400,758452,662478
    median_ns:
      baseline: 2074535
      insertion: 758452
  - limit: 1000
    samples_ns:
      baseline[7]: 92571353,72052394,93621145,125011899,130047745,106038630,94933362
      insertion[7]: 3122855,2208597,2503891,2605124,2788160,2875352,2442570
    median_ns:
      baseline: 94933362
      insertion: 2605124
~~~
