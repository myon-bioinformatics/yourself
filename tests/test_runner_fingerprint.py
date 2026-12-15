import hashlib, json, subprocess, sys, urllib.error, urllib.request
from pathlib import Path; from types import SimpleNamespace

import pytest

import yourself


from scripts.yourself_support import load_vendored


run_cli = load_vendored("yourself_cli_args", "vendor/cli_args.py").run_cli

ROOT = Path(__file__).resolve().parents[1]


def _fake_imds_opener(payload, *, exc=None):
    class Response:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def read(self, size=-1):
            return json.dumps(payload).encode("utf-8")

    class Opener:
        def open(self, request, timeout=1):
            if exc:
                raise exc
            return Response()

    return Opener()


def test_schema_and_env_soft_missing(monkeypatch):
    monkeypatch.delenv("RUNNER_OS", raising=False)
    fp = yourself.runner_fingerprint(environ={}, root="/nope", etc_root="/nope/etc", sys_root="/nope/sys")
    assert fp["schema"] == "runner-fingerprint/1"
    assert fp["github_actions_env"]["RUNNER_OS"] == {"ok": False, "reason": "unset"}
    assert fp["imds"] is None


def test_imagedata_garbage_and_missing(tmp_path, monkeypatch):
    monkeypatch.setattr(yourself.platform, "system", lambda: "Linux")
    img_dir = tmp_path / "imagegeneration"
    img_dir.mkdir()
    bad = img_dir / "imagedata.json"
    bad.write_text("{not json", encoding="utf-8")
    fp = yourself.runner_fingerprint(environ={}, root=str(tmp_path),
                                     etc_root=str(tmp_path), sys_root=str(tmp_path))
    assert fp["imagedata"]["ok"] is False
    assert fp["imagedata"]["reason"] == "invalid_json"


def test_imagedata_success(tmp_path, monkeypatch):
    monkeypatch.setattr(yourself.platform, "system", lambda: "Linux")
    img_dir = tmp_path / "imagegeneration"
    img_dir.mkdir()
    (img_dir / "imagedata.json").write_text('{"image":"ubuntu-24.04"}', encoding="utf-8")
    fp = yourself.runner_fingerprint(environ={}, root=str(tmp_path),
                                     etc_root=str(tmp_path), sys_root=str(tmp_path))
    assert fp["imagedata"]["ok"] is True
    assert fp["imagedata"]["value"]["object"]["image"] == "ubuntu-24.04"


def test_image_os_version_in_fingerprint_and_summary():
    environ = {"ImageOS": "ubuntu24", "ImageVersion": "20261004.327.1"}
    fp = yourself.runner_fingerprint(environ=environ, root="/x", etc_root="/x", sys_root="/x")
    assert fp["github_actions_env"]["ImageOS"] == {"ok": True, "value": "ubuntu24"}
    assert fp["github_actions_env"]["ImageVersion"] == {"ok": True, "value": "20261004.327.1"}
    summary = yourself.runner_fingerprint_summary(fp)
    assert "ImageOS: ubuntu24" in summary
    assert "ImageVersion: 20261004.327.1" in summary


def test_imagedata_array_filters_group_detail_only(tmp_path, monkeypatch):
    monkeypatch.setattr(yourself.platform, "system", lambda: "Linux")
    img_dir = tmp_path / "imagegeneration"
    img_dir.mkdir()
    payload = [{"group": "Image", "detail": "ubuntu-24.04", "secret": "drop", "extra": 99}]
    (img_dir / "imagedata.json").write_text(json.dumps(payload), encoding="utf-8")
    fp = yourself.runner_fingerprint(environ={}, root=str(tmp_path), etc_root=str(tmp_path), sys_root=str(tmp_path))
    entry = fp["imagedata"]["value"]["entries"][0]
    assert entry == {"group": "Image", "detail": "ubuntu-24.04"}
    assert "secret" not in json.dumps(fp["imagedata"])
    assert "extra" not in json.dumps(fp["imagedata"])


def test_imagedata_github_array(tmp_path, monkeypatch):
    monkeypatch.setattr(yourself.platform, "system", lambda: "Linux")
    img_dir = tmp_path / "imagegeneration"
    img_dir.mkdir()
    payload = [{"group": "Image", "detail": "ubuntu-24.04"}, {"group": "OS", "detail": "linux"}]
    (img_dir / "imagedata.json").write_text(json.dumps(payload), encoding="utf-8")
    fp = yourself.runner_fingerprint(environ={}, root=str(tmp_path),
                                     etc_root=str(tmp_path), sys_root=str(tmp_path))
    assert fp["imagedata"]["ok"] is True
    assert fp["imagedata"]["value"]["kind"] == "array"
    assert fp["imagedata"]["value"]["entries"][0]["group"] == "Image"


def test_imagedata_deep_nesting_fails_soft(tmp_path, monkeypatch):
    monkeypatch.setattr(yourself.platform, "system", lambda: "Linux")
    img_dir = tmp_path / "imagegeneration"
    img_dir.mkdir()
    (img_dir / "imagedata.json").write_text("[" * 80000, encoding="utf-8")
    fp = yourself.runner_fingerprint(environ={}, root=str(tmp_path),
                                     etc_root=str(tmp_path), sys_root=str(tmp_path))
    assert fp["imagedata"]["ok"] is False
    assert fp["imagedata"]["reason"] in ("recursion_depth", "invalid_json")


def test_imagedata_read_oserror(tmp_path, monkeypatch):
    monkeypatch.setattr(yourself.platform, "system", lambda: "Linux")
    img_dir = tmp_path / "imagegeneration"
    img_dir.mkdir()
    target = img_dir / "imagedata.json"
    target.write_text("{}", encoding="utf-8")
    real_read = Path.open

    def fail_bytes(self, *args, **kwargs):
        if self == target:
            raise PermissionError
        return real_read(self, *args, **kwargs)

    monkeypatch.setattr(Path, "open", fail_bytes)
    fp = yourself.runner_fingerprint(environ={}, root=str(tmp_path), etc_root=str(tmp_path), sys_root=str(tmp_path))
    assert fp["imagedata"]["reason"] == "PermissionError"


def test_imagedata_unsupported_type(tmp_path, monkeypatch):
    monkeypatch.setattr(yourself.platform, "system", lambda: "Linux")
    img_dir = tmp_path / "imagegeneration"
    img_dir.mkdir()
    (img_dir / "imagedata.json").write_text('"scalar"', encoding="utf-8")
    fp = yourself.runner_fingerprint(environ={}, root=str(tmp_path), etc_root=str(tmp_path), sys_root=str(tmp_path))
    assert fp["imagedata"]["reason"] == "unsupported_type"


def test_os_release_parsed(tmp_path, monkeypatch):
    monkeypatch.setattr(yourself.platform, "system", lambda: "Linux")
    etc = tmp_path / "etc"
    etc.mkdir()
    (etc / "os-release").write_text('ID=ubuntu\nVERSION_ID="24.04"\n', encoding="utf-8")
    fp = yourself.runner_fingerprint(environ={}, root=str(tmp_path), etc_root=str(etc),
                                     sys_root=str(tmp_path))
    assert fp["os_identity"]["os_release"]["value"]["ID"] == "ubuntu"


def test_os_release_not_found(tmp_path, monkeypatch):
    monkeypatch.setattr(yourself.platform, "system", lambda: "Linux")
    fp = yourself.runner_fingerprint(environ={}, root=str(tmp_path), etc_root=str(tmp_path),
                                     sys_root=str(tmp_path))
    assert fp["os_identity"]["os_release"]["reason"] == "not_found"


def test_os_release_skips_comment_lines(tmp_path, monkeypatch):
    monkeypatch.setattr(yourself.platform, "system", lambda: "Linux")
    etc = tmp_path / "etc"
    etc.mkdir()
    (etc / "os-release").write_text('#ID=poison\nVERSION_ID="24.04"\n', encoding="utf-8")
    fp = yourself.runner_fingerprint(environ={}, root=str(tmp_path), etc_root=str(etc),
                                     sys_root=str(tmp_path))
    parsed = fp["os_identity"]["os_release"]["value"]
    assert parsed["VERSION_ID"] == "24.04"
    assert not any(key.startswith("#") for key in parsed)


def test_dmi_cloud_guess_and_waagent(tmp_path):
    dmi = tmp_path / "class" / "dmi" / "id"
    dmi.mkdir(parents=True)
    (dmi / "sys_vendor").write_text("Microsoft Corporation", encoding="utf-8")
    (dmi / "product_name").write_text("Virtual Machine", encoding="utf-8")
    (dmi / "chassis_asset_tag").write_text("", encoding="utf-8")
    wa = tmp_path / "var" / "lib" / "waagent"
    wa.mkdir(parents=True)
    fp = yourself.runner_fingerprint(environ={}, root=str(tmp_path), etc_root=str(tmp_path),
                                       sys_root=str(tmp_path))
    assert fp["cloud"]["guess"] == "azure"
    assert any("waagent" in item for item in fp["cloud"]["evidence"])


def test_cloud_guess_waagent_only(tmp_path):
    wa = tmp_path / "var" / "lib" / "waagent"
    wa.mkdir(parents=True)
    fp = yourself.runner_fingerprint(environ={}, root=str(tmp_path), etc_root=str(tmp_path),
                                     sys_root=str(tmp_path))
    assert fp["cloud"]["guess"] == "azure"
    assert fp["cloud"]["evidence"] == ["path:/var/lib/waagent"]


def test_dmi_empty_values_not_evidence(tmp_path):
    dmi = tmp_path / "class" / "dmi" / "id"
    dmi.mkdir(parents=True)
    (dmi / "sys_vendor").write_text("", encoding="utf-8")
    (dmi / "product_name").write_text("", encoding="utf-8")
    (dmi / "chassis_asset_tag").write_text("", encoding="utf-8")
    fp = yourself.runner_fingerprint(environ={}, root=str(tmp_path), etc_root=str(tmp_path),
                                     sys_root=str(tmp_path))
    assert fp["cloud"]["evidence"] == []


def test_waagent_exists_oserror(tmp_path, monkeypatch):
    target = tmp_path / "var" / "lib" / "waagent"

    def boom(self):
        raise OSError("denied")

    monkeypatch.setattr(type(target), "exists", boom)
    fp = yourself.runner_fingerprint(environ={}, root=str(tmp_path), etc_root=str(tmp_path),
                                     sys_root=str(tmp_path))
    assert fp["cloud"]["waagent"]["reason"] == "OSError"


def test_unreadable_dmi(tmp_path, monkeypatch):
    dmi = tmp_path / "class" / "dmi" / "id"
    dmi.mkdir(parents=True)
    path = dmi / "sys_vendor"

    def boom(_self, *args, **kwargs):
        raise PermissionError

    monkeypatch.setattr(type(path), "read_text", boom)
    fp = yourself.runner_fingerprint(environ={}, root=str(tmp_path), etc_root=str(tmp_path),
                                     sys_root=str(tmp_path))
    assert fp["cloud"]["dmi"]["sys_vendor"]["reason"] == "PermissionError"


def test_dpkg_count_and_list_file(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(yourself.platform, "system", lambda: "Linux")
    monkeypatch.setattr(yourself.shutil, "which", lambda name: "/usr/bin/dpkg-query" if name == "dpkg-query" else None)
    payload = b"pkg-a\t1.0\n   \npkg-b\t2.0\n"

    def run(argv, **kwargs):
        assert argv[0] == "/usr/bin/dpkg-query"
        return SimpleNamespace(returncode=0, stdout=payload, stderr=b"")

    monkeypatch.setattr(yourself.subprocess, "run", run)
    fp = yourself.runner_fingerprint(environ={}, root=str(tmp_path), etc_root=str(tmp_path),
                                     sys_root=str(tmp_path), dpkg_list_path="packages.txt")
    assert fp["dpkg"]["ok"] is True
    assert fp["dpkg"]["value"]["count"] == 2
    text = payload.decode("utf-8")
    assert fp["dpkg"]["value"]["sha256"] == hashlib.sha256(text.encode("utf-8")).hexdigest()
    assert fp["dpkg"]["value"]["list_path"]["value"] == "packages.txt"
    assert (tmp_path / "packages.txt").read_text(encoding="utf-8") == text


def test_dpkg_sha256_known_input(monkeypatch):
    monkeypatch.setattr(yourself.platform, "system", lambda: "Linux")
    monkeypatch.setattr(yourself.shutil, "which", lambda name: "/dpkg-query")
    payload = b"alpha\t1.0\nbeta\t2.0\n"
    monkeypatch.setattr(yourself.subprocess, "run",
                        lambda *a, **k: SimpleNamespace(returncode=0, stdout=payload, stderr=b""))
    fp = yourself.runner_fingerprint(environ={}, root="/x", etc_root="/x", sys_root="/x")
    digest = hashlib.sha256(payload.decode("utf-8").encode("utf-8")).hexdigest()
    assert fp["dpkg"]["value"]["sha256"] == digest


def test_dpkg_oserror(monkeypatch):
    monkeypatch.setattr(yourself.platform, "system", lambda: "Linux")
    monkeypatch.setattr(yourself.shutil, "which", lambda name: "/dpkg-query")

    def boom(*args, **kwargs):
        raise OSError("nope")

    monkeypatch.setattr(yourself.subprocess, "run", boom)
    assert yourself.runner_fingerprint(environ={}, root="/x", etc_root="/x", sys_root="/x")["dpkg"]["reason"] == "OSError"


def test_dpkg_not_available(monkeypatch):
    monkeypatch.setattr(yourself.shutil, "which", lambda name: None)
    fp = yourself.runner_fingerprint(environ={}, root="/x", etc_root="/x", sys_root="/x")
    assert fp["dpkg"] == {"ok": False, "reason": "not_available"}


def test_dpkg_non_linux(monkeypatch):
    monkeypatch.setattr(yourself.platform, "system", lambda: "Darwin")
    monkeypatch.setattr(yourself.shutil, "which", lambda name: "/dpkg-query")
    fp = yourself.runner_fingerprint(environ={}, root="/x", etc_root="/x", sys_root="/x")
    assert fp["dpkg"]["reason"] == "unsupported_platform"


def test_runner_cache_and_receipt_share_one_observation_per_key(tmp_path, monkeypatch):
    reads = []
    original = yourself._env_soft
    def counted(name, environ):
        reads.append(name)
        return original(name, environ)
    monkeypatch.setattr(yourself, "_env_soft", counted)
    monkeypatch.setattr(yourself, "_dpkg_inventory", lambda **kw: None)
    env = {"AGENT_TOOLSDIRECTORY": str(tmp_path)}
    for key in ("AGENT_TOOLSDIRECTORY", "RUNNER_TOOL_CACHE"):
        reads.clear()
        env[key] = str(tmp_path / key)
        fp = yourself.runner_fingerprint(environ=env, root=tmp_path, etc_root=tmp_path, sys_root=tmp_path)
        assert reads.count("AGENT_TOOLSDIRECTORY") == reads.count("RUNNER_TOOL_CACHE") == 1
        assert fp["tool_cache"] == fp["github_actions_env"][key] == {"ok": True, "value": env[key]}
        assert fp["tool_cache"] is not fp["github_actions_env"][key]


def test_tool_cache_inventory(tmp_path):
    cache = tmp_path / "cache"
    (cache / "node" / "20.0.0" / "x64").mkdir(parents=True)
    (cache / "Python" / "3.12.3" / "x64").mkdir(parents=True)
    fp = yourself.runner_fingerprint(environ={"RUNNER_TOOL_CACHE": str(cache)},
                                     root=str(tmp_path), etc_root=str(tmp_path), sys_root=str(tmp_path))
    tools = fp["tool_cache_contents"][0]["value"]["tools"]
    assert tools["node"] == ["20.0.0"]
    assert tools["Python"] == ["3.12.3"]


def test_imds_not_called_by_default(monkeypatch):
    def forbidden(*args, **kwargs):
        pytest.fail("urllib used without opt-in")

    monkeypatch.setattr(urllib.request, "build_opener", forbidden)
    fp = yourself.runner_fingerprint(environ={}, root="/x", etc_root="/x", sys_root="/x")
    assert fp["imds"] is None


def test_imds_opt_in_allowlist(monkeypatch):
    payload = {"compute": {"osType": "Linux", "vmSize": "Standard_D2s_v3", "location": "eastus",
                            "subscriptionId": "SECRET-SUB", "resourceGroupName": "rg",
                            "vmId": "vm-id", "name": "hostname", "tags": "sensitive"}}
    monkeypatch.setattr(urllib.request, "build_opener",
                        lambda *args, **kwargs: _fake_imds_opener(payload))
    fp = yourself.runner_fingerprint(environ={}, root="/x", etc_root="/x", sys_root="/x", imds=True)
    assert fp["imds"]["ok"] is True
    blob = json.dumps(fp["imds"])
    assert "SECRET" not in blob
    assert "hostname" not in blob
    assert fp["imds"]["value"]["compute"]["osType"] == "Linux"


@pytest.mark.parametrize("exc,reason", [
    (TimeoutError(), "timeout"),
    (OSError("down"), "OSError"),
])
def test_imds_errors(monkeypatch, exc, reason):
    monkeypatch.setattr(urllib.request, "build_opener",
                        lambda *args, **kwargs: _fake_imds_opener({}, exc=exc))
    fp = yourself.runner_fingerprint(environ={}, root="/x", etc_root="/x", sys_root="/x", imds=True)
    assert fp["imds"]["reason"] == reason


def test_imds_url_error(monkeypatch):
    import urllib.error
    monkeypatch.setattr(urllib.request, "build_opener",
                        lambda *args, **kwargs: _fake_imds_opener({}, exc=urllib.error.URLError("nope")))
    fp = yourself.runner_fingerprint(environ={}, root="/x", etc_root="/x", sys_root="/x", imds=True)
    assert fp["imds"]["reason"] == "url_error"


def test_summary_human_readable():
    fp = {"schema": "runner-fingerprint/1",
          "github_actions_env": {"RUNNER_OS": {"ok": True, "value": "Linux"},
                                 "RUNNER_ARCH": {"ok": True, "value": "X64"},
                                 "RUNNER_ENVIRONMENT": {"ok": False, "reason": "unset"},
                                 "ImageOS": {"ok": True, "value": "ubuntu24"},
                                 "ImageVersion": {"ok": True, "value": "20241001.1.0"}},
          "os_identity": {"platform": "Linux",
                          "os_release": {"ok": True, "value": {"PRETTY_NAME": "Ubuntu 24.04 LTS"}}},
          "cloud": {"guess": "azure", "evidence": ["dmi:sys_vendor=Microsoft"]},
          "dpkg": {"ok": True, "value": {"count": 3, "sha256": "a" * 64}},
          "tool_cache_contents": [{"ok": True, "value": {"tools": {"node": ["20"]}}}],
          "imds": {"ok": True, "value": {"compute": {"osType": "Linux", "location": "eastus"}}}}
    text = yourself.runner_fingerprint_summary(fp)
    assert "RUNNER_OS: Linux" in text
    assert "cloud_guess: azure" in text
    assert "imds: ok (osType=Linux, location=eastus)" in text


def test_summary_os_release_id_fallback():
    fp = {"schema": "runner-fingerprint/1",
          "github_actions_env": {k: {"ok": False, "reason": "unset"} for k in
                                 ("RUNNER_OS", "RUNNER_ARCH", "RUNNER_ENVIRONMENT", "ImageOS", "ImageVersion")},
          "os_identity": {"platform": "Linux",
                          "os_release": {"ok": True, "value": {"ID": "ubuntu", "VERSION_ID": "24.04"}}},
          "cloud": {"guess": None, "evidence": []},
          "dpkg": {"ok": False, "reason": "not_available"},
          "tool_cache_contents": [],
          "imds": None}
    assert "os: ubuntu 24.04" in yourself.runner_fingerprint_summary(fp)


@pytest.mark.parametrize("argv", [
    [],
    ["--minimal"],
    ["--format", "json"],
    ["--no-probes", "--no-network"],
])
def test_cli_default_unchanged_without_runner_env(argv):
    proc = run_cli(ROOT / "yourself.py", *argv, timeout=60)
    assert proc.returncode in (0, 2)
    assert "runner-fingerprint" not in proc.stdout
    assert "runner-fingerprint/1" not in proc.stdout


def test_default_text_keys_probe_delta_only(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(yourself.shutil, "which", lambda name: None)
    monkeypatch.setattr(yourself, "probe_all",
                        lambda **kwargs: {"synthetic.probe": {"ok": True, "lines": ["ok"], "truncated": False}})

    def keys(argv):
        import io
        from contextlib import redirect_stdout
        buf = io.StringIO()
        with redirect_stdout(buf):
            yourself.main(argv)
        return {line.split(":", 1)[0] for line in buf.getvalue().splitlines() if ":" in line}

    full = keys([])
    no_probes = keys(["--no-probes"])
    assert "local_time" in full
    assert full - no_probes <= {"synthetic.probe"}


def test_cli_runner_env_json():
    proc = run_cli(ROOT / "yourself.py", "--runner-env", "--runner-env-json", timeout=60)
    assert proc.returncode == 0
    data = proc.json()
    assert data["schema"] == "runner-fingerprint/1"


def test_runner_env_flags_require_runner_env(capsys):
    assert yourself.main(["--runner-env-json"]) == 2
    assert "require --runner-env" in capsys.readouterr().err


def test_cli_runner_env_imds_mocked(monkeypatch, capsys):
    monkeypatch.setattr(yourself, "_imds_facts",
                        lambda **kwargs: {"ok": True, "value": {"compute": {"osType": "Linux"}}})
    assert yourself.main(["--runner-env", "--runner-env-json", "--runner-env-imds"]) == 0
    data = json.loads(capsys.readouterr().out)
    assert data["imds"]["ok"] is True


def test_github_step_summary_success_contents(tmp_path, monkeypatch, capsys):
    summary = tmp_path / "summary.md"
    summary.write_text("prior\n", encoding="utf-8")
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(summary))
    assert yourself.main(["--runner-env", "--runner-env-github-summary"]) == 0
    body = summary.read_text(encoding="utf-8")
    assert body.startswith("prior\n")
    assert "## Runner fingerprint" in body
    assert "RUNNER_OS:" in body
    assert capsys.readouterr().out.startswith("Runner fingerprint")


def test_mac_os_identity(monkeypatch):
    monkeypatch.setattr(yourself.platform, "system", lambda: "Darwin")
    monkeypatch.setattr(yourself.platform, "mac_ver", lambda: ("14.0", ("", "", ""), "arm64"))
    fp = yourself.runner_fingerprint(environ={}, root="/x", etc_root="/x", sys_root="/x")
    assert fp["os_identity"]["mac_ver"]["ok"] is True


def test_windows_os_identity(monkeypatch):
    monkeypatch.setattr(yourself.platform, "system", lambda: "Windows")
    monkeypatch.setattr(yourself.platform, "win32_ver", lambda: ("11", "10.0.22631", "SP0", "Multiprocessor"))
    fp = yourself.runner_fingerprint(environ={}, root="/x", etc_root="/x", sys_root="/x")
    assert fp["os_identity"]["win32_ver"]["ok"] is True


def test_unknown_platform_os_identity(monkeypatch):
    monkeypatch.setattr(yourself.platform, "system", lambda: "FreeBSD")
    fp = yourself.runner_fingerprint(environ={}, root="/x", etc_root="/x", sys_root="/x")
    assert fp["os_identity"]["detail"]["reason"] == "unsupported_platform"


def test_windows_imagedata_path(monkeypatch, tmp_path):
    monkeypatch.setattr(yourself.platform, "system", lambda: "Windows")
    target = tmp_path / "imagedata.json"
    target.write_text('{"image":"windows-2022"}', encoding="utf-8")

    def paths(root="/"):
        return [target]

    monkeypatch.setattr(yourself, "_imagedata_paths", paths)
    fp = yourself.runner_fingerprint(environ={}, root=str(tmp_path), etc_root=str(tmp_path), sys_root=str(tmp_path))
    assert fp["imagedata"]["value"]["object"]["image"] == "windows-2022"


def test_cloud_guess_aws_from_dmi(tmp_path):
    dmi = tmp_path / "class" / "dmi" / "id"
    dmi.mkdir(parents=True)
    (dmi / "sys_vendor").write_text("Amazon EC2", encoding="utf-8")
    (dmi / "product_name").write_text("t3.micro", encoding="utf-8")
    (dmi / "chassis_asset_tag").write_text("", encoding="utf-8")
    fp = yourself.runner_fingerprint(environ={}, root=str(tmp_path), etc_root=str(tmp_path), sys_root=str(tmp_path))
    assert fp["cloud"]["guess"] == "aws"
    assert "dmi:sys_vendor:aws" in fp["cloud"]["evidence"]


def test_cloud_guess_gcp_from_dmi(tmp_path):
    dmi = tmp_path / "class" / "dmi" / "id"
    dmi.mkdir(parents=True)
    (dmi / "sys_vendor").write_text("Google", encoding="utf-8")
    (dmi / "product_name").write_text("Google Compute Engine", encoding="utf-8")
    (dmi / "chassis_asset_tag").write_text("", encoding="utf-8")
    fp = yourself.runner_fingerprint(environ={}, root=str(tmp_path), etc_root=str(tmp_path), sys_root=str(tmp_path))
    assert fp["cloud"]["guess"] == "gcp"
    assert "dmi:sys_vendor:gcp" in fp["cloud"]["evidence"]


def test_agent_toolsdirectory_fallback(tmp_path):
    cache = tmp_path / "tools"
    cache.mkdir()
    fp = yourself.runner_fingerprint(environ={"AGENT_TOOLSDIRECTORY": str(cache)},
                                     root=str(tmp_path), etc_root=str(tmp_path), sys_root=str(tmp_path))
    assert fp["tool_cache"]["ok"] is True


def test_dpkg_failures(monkeypatch):
    monkeypatch.setattr(yourself.platform, "system", lambda: "Linux")
    monkeypatch.setattr(yourself.shutil, "which", lambda name: "/dpkg-query")

    def timeout(argv, **kwargs):
        raise subprocess.TimeoutExpired(argv, 1)

    monkeypatch.setattr(yourself.subprocess, "run", timeout)
    assert yourself.runner_fingerprint(environ={}, root="/x", etc_root="/x", sys_root="/x")["dpkg"]["reason"] == "timeout"

    def bad_exit(argv, **kwargs):
        return SimpleNamespace(returncode=1, stdout=b"", stderr=b"boom")

    monkeypatch.setattr(yourself.subprocess, "run", bad_exit)
    assert yourself.runner_fingerprint(environ={}, root="/x", etc_root="/x", sys_root="/x")["dpkg"]["reason"] == "nonzero_exit"


def test_dpkg_list_write_error(tmp_path, monkeypatch):
    monkeypatch.setattr(yourself.platform, "system", lambda: "Linux")
    monkeypatch.setattr(yourself.shutil, "which", lambda name: "/dpkg-query")
    monkeypatch.setattr(yourself.subprocess, "run",
                        lambda *a, **k: SimpleNamespace(returncode=0, stdout=b"a\t1\n", stderr=b""))
    target = tmp_path / "missing" / "out.txt"
    fp = yourself.runner_fingerprint(environ={}, root=str(tmp_path), etc_root=str(tmp_path),
                                     sys_root=str(tmp_path), dpkg_list_path=str(target))
    assert fp["dpkg"]["value"]["list_path"]["reason"] == "FileNotFoundError"


def test_tool_cache_errors(tmp_path, monkeypatch):
    assert yourself._tool_cache_inventory(str(tmp_path / "nope"))["reason"] == "not_a_directory"
    cache = tmp_path / "cache"
    cache.mkdir()
    (cache / "broken").mkdir()
    real_iter = Path.iterdir

    def flaky_iter(self):
        if self.name == "broken":
            raise PermissionError
        return real_iter(self)

    monkeypatch.setattr(Path, "iterdir", flaky_iter)
    result = yourself._tool_cache_inventory(str(cache))
    assert result["entry_errors"][0]["reason"] == "PermissionError"


def test_summary_without_cloud_guess():
    fp = {"schema": "runner-fingerprint/1",
          "github_actions_env": {k: {"ok": False, "reason": "unset"} for k in
                                 ("RUNNER_OS", "RUNNER_ARCH", "RUNNER_ENVIRONMENT", "ImageOS", "ImageVersion")},
          "os_identity": {"platform": "Linux", "os_release": {"ok": False, "reason": "not_found"}},
          "cloud": {"guess": None, "evidence": []},
          "dpkg": {"ok": False, "reason": "not_available"},
          "tool_cache_contents": [],
          "imds": {"ok": False, "reason": "url_error"}}
    text = yourself.runner_fingerprint_summary(fp)
    assert "cloud_guess: (none)" in text
    assert "imds: (url_error)" in text


def test_github_summary_write_failure_soft(monkeypatch, tmp_path, capsys):
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(tmp_path / "missing" / "summary.md"))
    assert yourself.main(["--runner-env", "--runner-env-github-summary"]) == 0
    assert "GITHUB_STEP_SUMMARY" in capsys.readouterr().err


def test_imagedata_too_large(tmp_path, monkeypatch):
    monkeypatch.setattr(yourself.platform, "system", lambda: "Linux")
    img_dir = tmp_path / "imagegeneration"
    img_dir.mkdir()
    target = img_dir / "imagedata.json"
    target.write_bytes(b"x" * (yourself._IMAGEDATA_MAX_BYTES + 1))
    fp = yourself.runner_fingerprint(environ={}, root=str(tmp_path), etc_root=str(tmp_path), sys_root=str(tmp_path))
    assert fp["imagedata"]["reason"] == "too_large"


def test_imagedata_array_non_dict_element(tmp_path, monkeypatch):
    monkeypatch.setattr(yourself.platform, "system", lambda: "Linux")
    img_dir = tmp_path / "imagegeneration"
    img_dir.mkdir()
    (img_dir / "imagedata.json").write_text("[42, {\"group\": \"G\"}]", encoding="utf-8")
    fp = yourself.runner_fingerprint(environ={}, root=str(tmp_path), etc_root=str(tmp_path), sys_root=str(tmp_path))
    assert fp["imagedata"]["value"]["entries"][0]["value_type"] == "int"


def test_tool_cache_skips_plain_files(tmp_path):
    cache = tmp_path / "cache"
    cache.mkdir()
    (cache / "readme.txt").write_text("x", encoding="utf-8")
    (cache / "node" / "20").mkdir(parents=True)
    result = yourself._tool_cache_inventory(str(cache))
    assert list(result["value"]["tools"]) == ["node"]


def test_tool_cache_root_is_dir_oserror(tmp_path, monkeypatch):
    cache = tmp_path / "cache"
    cache.mkdir()
    real_is_dir = Path.is_dir

    def flaky(self):
        if self == cache:
            raise OSError("denied")
        return real_is_dir(self)

    monkeypatch.setattr(Path, "is_dir", flaky)
    assert yourself._tool_cache_inventory(str(cache))["reason"] == "OSError"


def test_tool_cache_iterdir_oserror(tmp_path, monkeypatch):
    cache = tmp_path / "cache"
    cache.mkdir()
    real_iter = Path.iterdir

    def flaky(self):
        if self == cache:
            raise PermissionError
        return real_iter(self)

    monkeypatch.setattr(Path, "iterdir", flaky)
    assert yourself._tool_cache_inventory(str(cache))["reason"] == "PermissionError"


def test_imds_http_error_status(monkeypatch):
    monkeypatch.setattr(urllib.request, "build_opener",
                        lambda *a, **k: _fake_imds_opener({}, exc=urllib.error.HTTPError(
                            "http://x", 401, "Unauthorized", {}, None)))
    fp = yourself.runner_fingerprint(environ={}, root="/x", etc_root="/x", sys_root="/x", imds=True)
    assert fp["imds"] == {"ok": False, "reason": "http_error", "status": 401}


def test_sanitize_imds_non_dict_compute():
    assert yourself._sanitize_imds_payload({"compute": "bad", "subscriptionId": "secret"}) == {}


def test_imds_compute_string_no_leak(monkeypatch):
    monkeypatch.setattr(urllib.request, "build_opener",
                        lambda *a, **k: _fake_imds_opener({"compute": "bad", "subscriptionId": "secret"}))
    fp = yourself.runner_fingerprint(environ={}, root="/x", etc_root="/x", sys_root="/x", imds=True)
    assert fp["imds"]["ok"] is True
    assert "secret" not in json.dumps(fp["imds"])
    assert fp["imds"]["value"] == {}


def test_imds_top_level_non_dict(monkeypatch):
    monkeypatch.setattr(urllib.request, "build_opener", lambda *a, **k: _fake_imds_opener([1, 2]))
    fp = yourself.runner_fingerprint(environ={}, root="/x", etc_root="/x", sys_root="/x", imds=True)
    assert fp["imds"]["value"] == {"type": "list"}


def test_imds_redirect_request_returns_none():
    opener = yourself._build_imds_opener()
    redirect = next(handler for handler in opener.handlers if type(handler).__name__ == "NoRedirect")
    request = urllib.request.Request("http://169.254.169.254/")
    assert redirect.redirect_request(request, None, 302, "Found", {}, "http://redirect/") is None


def test_imds_read_bytes_constant():
    assert yourself._IMDS_READ_BYTES == 65536


def test_imds_sends_metadata_header(monkeypatch):
    captured = {}

    class Opener:
        def open(self, request, timeout=1):
            captured["request"] = request
            return _fake_imds_opener({"compute": {"osType": "Linux"}}).open(request, timeout)

    monkeypatch.setattr(yourself, "_build_imds_opener", lambda: Opener())
    yourself.runner_fingerprint(environ={}, root="/x", etc_root="/x", sys_root="/x", imds=True)
    request = captured["request"]
    assert request.full_url == yourself._IMDS_INSTANCE_URL
    assert request.has_header("Metadata")
    assert request.get_header("Metadata") == "true"


def test_imds_instance_url_pinned():
    assert yourself._IMDS_INSTANCE_URL == (
        "http://169.254.169.254/metadata/instance?api-version=2021-02-01")


def test_imds_read_capped_at_64k(monkeypatch):
    seen = {}

    class Response:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def read(self, size=-1):
            seen["size"] = size
            return b"{}"

    class Opener:
        def open(self, request, timeout=1):
            return Response()

    monkeypatch.setattr(yourself, "_build_imds_opener", lambda: Opener())
    yourself.runner_fingerprint(environ={}, root="/x", etc_root="/x", sys_root="/x", imds=True)
    assert seen["size"] == yourself._IMDS_READ_BYTES


def test_github_summary_unset_env(monkeypatch, capsys):
    import builtins
    monkeypatch.delenv("GITHUB_STEP_SUMMARY", raising=False)
    real_open = builtins.open

    def guard(path, *args, **kwargs):
        if path is None:
            pytest.fail("open(None) must not be called")
        return real_open(path, *args, **kwargs)

    monkeypatch.setattr(builtins, "open", guard)
    assert yourself.main(["--runner-env", "--runner-env-github-summary"]) == 0
    assert capsys.readouterr().out.startswith("Runner fingerprint")


def test_imds_opener_disables_proxy_and_redirects(monkeypatch):
    recorded = []

    def spy(*handlers):
        recorded.extend(handlers)

        class Opener:
            def open(self, request, timeout=1):
                return _fake_imds_opener({"compute": {"osType": "Linux"}}).open(request, timeout)

        return Opener()

    monkeypatch.setattr(urllib.request, "build_opener", spy)
    yourself.runner_fingerprint(environ={}, root="/x", etc_root="/x", sys_root="/x", imds=True)
    assert any(isinstance(handler, urllib.request.ProxyHandler) for handler in recorded)
    proxy = next(handler for handler in recorded if isinstance(handler, urllib.request.ProxyHandler))
    assert proxy.proxies == {}
    assert any(type(handler).__name__ == "NoRedirect" for handler in recorded)


def test_imds_invalid_json_from_wire(monkeypatch):
    class BadJsonOpener:
        def open(self, request, timeout=1):
            class Response:
                def __enter__(self):
                    return self

                def __exit__(self, *args):
                    return False

                def read(self, size=-1):
                    return b"{not-json"

            return Response()

    monkeypatch.setattr(yourself, "_build_imds_opener", lambda: BadJsonOpener())
    fp = yourself.runner_fingerprint(environ={}, root="/x", etc_root="/x", sys_root="/x", imds=True)
    assert fp["imds"]["reason"] == "invalid_json"


def test_summary_skips_os_line_on_darwin():
    fp = {"schema": "runner-fingerprint/1",
          "github_actions_env": {k: {"ok": False, "reason": "unset"} for k in
                                 ("RUNNER_OS", "RUNNER_ARCH", "RUNNER_ENVIRONMENT", "ImageOS", "ImageVersion")},
          "os_identity": {"platform": "Darwin", "mac_ver": {"ok": True, "value": ("14", (), "")}},
          "cloud": {"guess": None, "evidence": []},
          "dpkg": {"ok": False, "reason": "unsupported_platform"},
          "tool_cache_contents": [],
          "imds": None}
    text = yourself.runner_fingerprint_summary(fp)
    assert not any(line.startswith("os:") for line in text.splitlines())


def test_summary_omits_dpkg_when_not_ok_without_reason():
    fp = {"schema": "runner-fingerprint/1",
          "github_actions_env": {k: {"ok": False, "reason": "unset"} for k in
                                 ("RUNNER_OS", "RUNNER_ARCH", "RUNNER_ENVIRONMENT", "ImageOS", "ImageVersion")},
          "os_identity": {"platform": "Linux", "os_release": {"ok": False, "reason": "not_found"}},
          "cloud": {"guess": None, "evidence": []},
          "dpkg": {"ok": False},
          "tool_cache_contents": [],
          "imds": None}
    assert "dpkg_packages" not in yourself.runner_fingerprint_summary(fp)


def test_mutation_script_zero_survivors(record_testsuite_property):
    proc = run_cli(ROOT / "scripts" / "runner_fingerprint_mutations.py",
                   cwd=ROOT, timeout=120)
    record_testsuite_property("runner_fingerprint_mutations", proc.stdout)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert "survivors: 0" in proc.stdout
    assert "incomplete: 0" in proc.stdout


@pytest.mark.parametrize("node,expected", [
    ("test_ok", "SURVIVE"), ("test_bad", "KILL"), ("test_setup", "ERROR"),
    ("test_skip", "ERROR"), ("test_missing", "ERROR"),
])
def test_mutation_receipt_distinguishes_call_failure_from_incomplete(tmp_path, node, expected):
    from scripts import runner_fingerprint_mutations as mutations

    source = tmp_path / "test_native.py"
    source.write_text(
        "import pytest\n"
        "def test_ok(): pass\n"
        "def test_bad(): assert False\n"
        "@pytest.fixture\n"
        "def broken(): raise RuntimeError('setup')\n"
        "def test_setup(broken): pass\n"
        "def test_skip(): pytest.skip('unobserved')\n", encoding="utf-8")
    receipt = tmp_path / "native.jsonl"
    cli = load_vendored("yourself_cli_args", "vendor/cli_args.py")
    validate = load_vendored("yourself_xprobe", "vendor/xprobe.py").pytest_receipt
    proc = cli.run_command(cli.pytest_command(
        [str(source) + "::" + node], quiet=True,
        extra=["-p", "vendor.xprobe_pytest", "--xprobe-jsonl=" + str(receipt)]),
        cwd=ROOT, timeout=20)
    assert mutations._receipt_status(proc.returncode, receipt, 1, validate) == expected
    assert mutations._receipt_status(1, tmp_path / "missing.jsonl", 1, validate) == "ERROR"
    assert mutations._receipt_status(2, receipt, 1, validate) == "ERROR"


def test_dmi_identifiers_never_exposed(tmp_path):
    dmi = tmp_path / "class/dmi/id"
    dmi.mkdir(parents=True)
    for name in yourself._DMI_FILES:
        (dmi / name).write_text("Microsoft secret-device-123")
    cloud = yourself._dmi_facts(sys_root=tmp_path, root=tmp_path)
    assert cloud["guess"] == "azure"
    assert cloud["evidence"] == ["dmi:" + name + ":azure" for name in yourself._DMI_FILES]
    assert "secret-device-123" not in json.dumps(cloud)
    assert "Microsoft" not in json.dumps(cloud)


def test_imagedata_object_allowlist(tmp_path):
    path = tmp_path / "imagedata.json"
    path.write_text(json.dumps({"image": "ubuntu", "ImageOS": "ubuntu24",
                              "ImageVersion": "20261013", "vmId": "secret",
                              "secret-key": "secret", "hostname": "secret"}))
    result = yourself._parse_imagedata([path])
    assert result["value"]["object"] == {"image": "ubuntu", "ImageOS": "ubuntu24",
                                         "ImageVersion": "20261013"}
    assert result["value"]["keys"] == ["ImageOS", "ImageVersion", "image"]
    assert "secret" not in json.dumps(result)
    path.write_text('{"image": {"vmId": "secret"}}')
    assert yourself._parse_imagedata([path])["value"]["object"] == {}


def test_imagedata_read_is_bounded(tmp_path, monkeypatch):
    import io
    calls = []
    class Stream(io.BytesIO):
        def read(self, size=-1):
            calls.append(size)
            assert size == yourself._IMAGEDATA_MAX_BYTES + 1
            return super().read(size)
    monkeypatch.setattr(Path, "open", lambda *a, **k: Stream(b"x" * (yourself._IMAGEDATA_MAX_BYTES + 100)))
    assert yourself._parse_imagedata([tmp_path / "image"])["reason"] == "too_large"
    assert calls == [yourself._IMAGEDATA_MAX_BYTES + 1]


def test_runner_fingerprint_records_fresh_execution_identity(tmp_path, monkeypatch):
    from datetime import datetime, timezone

    monkeypatch.setattr(yourself, "_dpkg_inventory", lambda **kw: {"ok": False, "reason": "not_available"})
    env = {
        "GITHUB_REPOSITORY": "example/project",
        "GITHUB_RUN_ID": "123",
        "GITHUB_RUN_ATTEMPT": "1",
        "GITHUB_JOB": "test",
        "GITHUB_SHA": "a" * 40,
        "ImageOS": "ubuntu26",
        "GITHUB_TOKEN": "never-copy-this-token",
    }
    kwargs = {"root": str(tmp_path), "etc_root": str(tmp_path), "sys_root": str(tmp_path)}
    before = datetime.now(timezone.utc)
    first = yourself.runner_fingerprint(environ=env, **kwargs)
    second = yourself.runner_fingerprint(environ={**env, "GITHUB_RUN_ATTEMPT": "2",
                                                   "ImageOS": "ubuntu24"}, **kwargs)
    after = datetime.now(timezone.utc)
    for result, attempt, image in ((first, "1", "ubuntu26"), (second, "2", "ubuntu24")):
        stamp = datetime.fromisoformat(result["observed_at_utc"])
        assert stamp.utcoffset().total_seconds() == 0
        assert before <= stamp <= after
        observed = result["github_actions_env"]
        assert observed["GITHUB_RUN_ID"] == {"ok": True, "value": "123"}
        assert observed["GITHUB_RUN_ATTEMPT"] == {"ok": True, "value": attempt}
        assert observed["GITHUB_JOB"] == {"ok": True, "value": "test"}
        assert observed["GITHUB_SHA"] == {"ok": True, "value": "a" * 40}
        assert observed["ImageOS"] == {"ok": True, "value": image}
        assert "GITHUB_TOKEN" not in observed
        assert "never-copy-this-token" not in json.dumps(result)
        assert f"GITHUB_RUN_ATTEMPT: {attempt}" in yourself.runner_fingerprint_summary(result)
    assert datetime.fromisoformat(first["observed_at_utc"]) <= datetime.fromisoformat(second["observed_at_utc"])
    missing = yourself.runner_fingerprint(environ={}, **kwargs)
    assert missing["github_actions_env"]["GITHUB_RUN_ATTEMPT"] == {"ok": False, "reason": "unset"}


def test_ci_fingerprint_observes_once_and_renders_same_receipt(tmp_path, monkeypatch, capsys):
    from scripts import ci_checks
    provider = load_vendored("yourself_cli_args", "vendor/cli_args.py")
    receipt = {"schema": "runner-fingerprint/1", "observed_at_utc": "2026-12-04T00:00:00+00:00"}
    payload = yourself.to_json(receipt)
    calls = []
    def run(command, **kwargs):
        calls.append(command)
        return SimpleNamespace(returncode=0, stdout=payload, stderr="")
    monkeypatch.setattr(provider, "run_command", run)
    path = tmp_path / "fingerprint.json"
    assert ci_checks._cmd_runner_fingerprint(SimpleNamespace(out=str(path))) == 0
    assert len(calls) == 1
    assert path.read_text(encoding="utf-8") == payload
    assert capsys.readouterr().out == yourself.runner_fingerprint_summary(receipt)


def test_ci_fingerprint_rejects_wrong_receipt_without_publication(tmp_path, monkeypatch):
    from scripts import ci_checks
    provider = load_vendored("yourself_cli_args", "vendor/cli_args.py")
    monkeypatch.setattr(provider, "run_command", lambda *args, **kwargs:
                        SimpleNamespace(returncode=0, stdout='{"schema":"old"}', stderr=""))
    path = tmp_path / "fingerprint.json"
    with pytest.raises(ValueError, match="runner-fingerprint/1"):
        ci_checks._cmd_runner_fingerprint(SimpleNamespace(out=str(path)))
    assert not path.exists()
