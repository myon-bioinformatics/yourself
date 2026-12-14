#!/usr/bin/env python3
"""Mutation checks for runner fingerprint helpers; expects zero survivors."""
import sys, tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "yourself.py"
TESTS = ROOT / "tests" / "test_runner_fingerprint.py"

if __name__ == "__main__" and not __package__:
    sys.path.insert(0, str(ROOT))
import yourself
from scripts.yourself_support import load_vendored

# Each mutation is (name, old, new, pytest node ids that must fail if mutation survives)
MUTATIONS = [
    ("imagedata_unbounded_read", "raw = stream.read(_IMAGEDATA_MAX_BYTES + 1)",
     "raw = stream.read()", ["test_imagedata_read_is_bounded"]),
    ("imagedata_object_leak", '"object": safe}', '"object": data}',
     ["test_imagedata_object_allowlist"]),
    ("dmi_raw_leak", '"dmi": safe_fields', '"dmi": fields',
     ["test_dmi_identifiers_never_exposed"]),

    ("imds_default_on", 'if imds:\n        fingerprint["imds"]', 'fingerprint["imds"]',
     ["test_imds_not_called_by_default"]),
    ("imagedata_oserror_skip",
     'except OSError as error:\n            return _soft_err(type(error).__name__, path=str(path))',
     'except OSError as error:\n            continue',
     ["test_imagedata_read_oserror"]),
    ("tool_cache_no_fallback",
     'if not tool_cache["ok"]:\n        tool_cache = _env_soft("AGENT_TOOLSDIRECTORY", environ)',
     'if False and not tool_cache["ok"]:\n        tool_cache = _env_soft("AGENT_TOOLSDIRECTORY", environ)',
     ["test_agent_toolsdirectory_fallback"]),
    ("summary_write_exit2",
     'print("GITHUB_STEP_SUMMARY: " + type(error).__name__, file=sys.stderr)',
     'print(type(error).__name__, file=sys.stderr)\n                    return 2',
     ["test_github_summary_write_failure_soft"]),
    ("dpkg_list_fail_hard",
     'return {"ok": True, "value": {"count": len(lines), "sha256": digest,\n'
     '                                          "list_path": _soft_err(type(error).__name__)}}',
     'raise OSError("mutated")',
     ["test_dpkg_list_write_error"]),
    ("waagent_azure_guess",
     'if waagent_present:\n        evidence.append("path:/var/lib/waagent")',
     'if False and waagent_present:\n        evidence.append("path:/var/lib/waagent")',
     ["test_cloud_guess_waagent_only"]),
    ("os_release_skip_comments",
     'if "=" in line and not line.startswith("#"):',
     'if "=" in line:',
     ["test_os_release_skips_comment_lines"]),
    ("dpkg_oserror_raise",
     '    except OSError as error:\n        return _soft_err(type(error).__name__)\n    if done.returncode:',
     '    except OSError as error:\n        raise\n    if done.returncode:',
     ["test_dpkg_oserror"]),
    ("dpkg_count_blank_lines",
     'lines = [line for line in text.splitlines() if line.strip()]',
     'lines = [line for line in text.splitlines() if line]',
     ["test_dpkg_count_and_list_file"]),
    ("imds_drop_compute_allowlist",
     '_IMDS_COMPUTE_ALLOW = ("osType", "location", "vmSize", "sku", "offer", "version")',
     '_IMDS_COMPUTE_ALLOW = ("subscriptionId", "vmId", "name", "tags")',
     ["test_imds_opt_in_allowlist"]),
    ("summary_no_pretty_fallback", 'parsed.get("PRETTY_NAME") or "%s %s"',
     'parsed.get("PRETTY_NAME") or "?"',
     ["test_summary_os_release_id_fallback"]),
    ("dmi_empty_evidence", 'if item.get("ok") and item.get("value"):',
     'if item.get("ok"):\n            evidence.append("dmi:" + name)',
     ["test_dmi_empty_values_not_evidence"]),
    ("waagent_exists_oserror",
     '    except OSError as error:\n        waagent_present = None',
     '    except OSError as error:\n        raise',
     ["test_waagent_exists_oserror"]),
    ("summary_imds_ok", 'lines.append("imds: ok"',
     'lines.append("imds: skipped"',
     ["test_summary_human_readable"]),
    ("runner_flags_silent",
     'if runner_flags and not args.runner_env:\n        print("runner-env flags require --runner-env", file=sys.stderr)\n        return 2',
     'if False and runner_flags and not args.runner_env:\n        print("runner-env flags require --runner-env", file=sys.stderr)\n        return 2',
     ["test_runner_env_flags_require_runner_env"]),
    ("imagedata_skip_too_large",
     'if len(raw) > _IMAGEDATA_MAX_BYTES:',
     'if False and len(raw) > _IMAGEDATA_MAX_BYTES:',
     ["test_imagedata_too_large"]),
    ("imagedata_drop_non_dict_array_items",
     '            else:\n                entries.append({"value_type": type(item).__name__})',
     '            else:\n                pass',
     ["test_imagedata_array_non_dict_element"]),
    ("imds_proxy_handler_removed",
     'urllib.request.ProxyHandler({}), NoRedirect())',
     'NoRedirect())',
     ["test_imds_opener_disables_proxy_and_redirects"]),
    ("github_summary_write_noop",
     '                        stream.write("\\n## Runner fingerprint\\n\\n")\n                        stream.write(runner_fingerprint_summary(fingerprint))',
     '                        pass',
     ["test_github_step_summary_success_contents"]),
    ("imds_compute_non_dict_leak",
     '    if not isinstance(compute, dict):\n        return {}',
     '    if not isinstance(compute, dict):\n        return data',
     ["test_sanitize_imds_non_dict_compute", "test_imds_compute_string_no_leak"]),
    ("imds_invalid_json_ok",
     '    if not loaded["ok"]:\n        return loaded',
     '    if not loaded["ok"]:\n        return _soft_ok({})',
     ["test_imds_invalid_json_from_wire"]),
    ("tool_cache_keep_files",
     '            if not tool_dir.is_dir():\n                continue',
     '            if not tool_dir.is_dir():\n                tools[name] = []\n                continue',
     ["test_tool_cache_skips_plain_files"]),
    ("github_summary_force_open",
     'if summary_path:',
     'if True:',
     ["test_github_summary_unset_env"]),
    ("imds_unlimited_read",
     'raw = response.read(_IMDS_READ_BYTES)',
     'raw = response.read()',
     ["test_imds_read_capped_at_64k"]),
    ("imds_redirect_enabled",
     '        def redirect_request(self, req, fp, code, msg, headers, newurl):\n            return None',
     '        def redirect_request(self, req, fp, code, msg, headers, newurl):\n            return urllib.request.Request(newurl)',
     ["test_imds_redirect_request_returns_none"]),
    ("imds_metadata_header_removed",
     'headers={"Metadata": "true"}',
     'headers={}',
     ["test_imds_sends_metadata_header"]),
    ("imds_read_bytes_wrong",
     '_IMDS_READ_BYTES = 65536',
     '_IMDS_READ_BYTES = 32768',
     ["test_imds_read_bytes_constant", "test_imds_read_capped_at_64k"]),
    ("dpkg_sha256_broken",
     'digest = hashlib.sha256(text.encode("utf-8")).hexdigest()',
     'digest = "0" * 64',
     ["test_dpkg_sha256_known_input"]),
    ("cloud_guess_aws_disabled",
     '    elif "amazon" in blob or "ec2" in blob:\n        guess = "aws"',
     '    elif False:\n        guess = "aws"',
     ["test_cloud_guess_aws_from_dmi"]),
    ("cloud_guess_gcp_disabled",
     '    elif "google" in blob:\n        guess = "gcp"',
     '    elif False:\n        guess = "gcp"',
     ["test_cloud_guess_gcp_from_dmi"]),
    ("runner_image_env_summary_omitted",
     '    for key in ("RUNNER_OS", "RUNNER_ARCH", "RUNNER_ENVIRONMENT", "ImageOS", "ImageVersion"):',
     '    for key in ("RUNNER_OS", "RUNNER_ARCH", "RUNNER_ENVIRONMENT"):',
     ["test_image_os_version_in_fingerprint_and_summary"]),
    ("runner_image_env_not_collected",
     '"ImageOS", "ImageVersion",',
     '',
     ["test_image_os_version_in_fingerprint_and_summary"]),
    ("imagedata_array_extra_keys_kept",
     'entries.append({key: item[key] for key in ("group", "detail") if key in item})',
     'entries.append(dict(item))',
     ["test_imagedata_array_filters_group_detail_only"]),
    ("imds_url_api_version_wrong",
     '_IMDS_INSTANCE_URL = "http://169.254.169.254/metadata/instance?api-version=2021-02-01"',
     '_IMDS_INSTANCE_URL = "http://169.254.169.254/metadata/instance?api-version=2019-06-01"',
     ["test_imds_instance_url_pinned", "test_imds_sends_metadata_header"]),
]


def _receipt_status(exit_code, receipt_path, expected_calls, validate):
    """A mutant is killed only by a completed test call failure."""
    if exit_code not in (0, 1) or expected_calls < 1:
        return "ERROR"
    try:
        receipt = validate(receipt_path.read_text(encoding="utf-8"),
                           expected_context={"repository": None, "commit_sha": None})
    except (OSError, ValueError):
        return "ERROR"
    phases = receipt["phase_counts"]
    calls = phases.get("call", {})
    if (receipt["exitstatus"] != exit_code or set(phases) != {"setup", "call", "teardown"}
            or phases["setup"] != {"passed": expected_calls}
            or phases["teardown"] != {"passed": expected_calls}
            or set(calls) - {"passed", "failed"} or sum(calls.values()) != expected_calls):
        return "ERROR"
    if exit_code == 0 and calls == {"passed": expected_calls}:
        return "SURVIVE"
    return "KILL" if exit_code == 1 and calls.get("failed", 0) else "ERROR"


def _run_tests(mutated_path, nodeids, receipt_path, cli_args, validate):
    nodes = ["%s::%s" % (TESTS, node) for node in nodeids]
    code = (
        "import importlib.util\n"
        "import sys\n"
        "spec = importlib.util.spec_from_file_location('yourself', %r)\n"
        "mod = importlib.util.module_from_spec(spec)\n"
        "sys.modules['yourself'] = mod\n"
        "spec.loader.exec_module(mod)\n"
        "import pytest\n"
        "raise SystemExit(pytest.main(%r))\n"
    ) % (str(mutated_path), ["-q", "-p", "vendor.xprobe_pytest", "-p", "no:cacheprovider",
                             "--xprobe-jsonl=" + str(receipt_path), *nodes])
    try:
        proc = cli_args.run_command(cli_args.Command((sys.executable, "-c", code)), cwd=ROOT, timeout=30)
    except OSError:
        return "ERROR", "launch failed"
    if proc.timed_out or proc.output_limited:
        return "ERROR", "incomplete execution"
    return _receipt_status(proc.returncode, receipt_path, len(nodes), validate), proc.returncode


def main():
    cli_args = load_vendored("yourself_cli_args", "vendor/cli_args.py")
    validate = load_vendored("yourself_xprobe", "vendor/xprobe.py").pytest_receipt
    original = SOURCE.read_text(encoding="utf-8")
    selected = sorted({node for _, _, _, nodes in MUTATIONS for node in nodes})
    if not selected:
        print("baseline: no selected tests")
        return 1
    with tempfile.TemporaryDirectory() as tmp:
        baseline, code = _run_tests(SOURCE, selected, Path(tmp) / "baseline.jsonl", cli_args, validate)
    if baseline != "SURVIVE":
        print("baseline: incomplete or failed (%s, %s)" % (baseline, code))
        return 1

    def mutant(mutation):
        name, old, new, nodeids = mutation
        if old not in original:
            return name, "ERROR", "pattern missing"
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "yourself.py"
            target.write_text(original.replace(old, new, 1), encoding="utf-8")
            status, code = _run_tests(target, nodeids, Path(tmp) / "receipt.jsonl", cli_args, validate)
        return name, status, code

    # Mutants are independent: each has its own temporary source and receipt,
    # and no shared pytest cache. Bounded by the CPUs this process may use now.
    cpus = yourself.resource_facts()
    with ThreadPoolExecutor(max_workers=min(4, cpus["usable_cpus"] or cpus["cpus"] or 1)) as pool:
        rows = list(pool.map(mutant, MUTATIONS))
    print("| mutation | result | exit |")
    print("| --- | --- | --- |")
    for name, status, code in rows:
        print("| %s | %s | %s |" % (name, status, code))
    print("")
    print("survivors: %d" % sum(status == "SURVIVE" for _, status, _ in rows))
    print("incomplete: %d" % sum(status == "ERROR" for _, status, _ in rows))
    return int(any(status != "KILL" for _, status, _ in rows))


if __name__ == "__main__":
    raise SystemExit(main())
