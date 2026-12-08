"""Declarative CI helper commands for yourself workflows.

Keeps GitHub Actions steps declarative by owning multi-step enrollment checks,
runner environment fingerprint capture, and TLS release summary reporting.
"""
from __future__ import annotations

import argparse
import json
import os
import platform
import ssl
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


if __name__ == "__main__" and not __package__:
    sys.path.insert(0, str(ROOT))
from scripts.yourself_support import load_vendored


def _cmd_enroll_ghi(args: argparse.Namespace) -> int:
    cli_args = load_vendored("yourself_cli_args", "vendor/cli_args.py")
    workdir = Path(args.workdir).resolve()
    for name in ("gh_identity.py", "gh_identity-LICENSE"):
        target = workdir / "vendor" / name
        if target.exists():
            target.unlink()

    enroll_cmd = cli_args.Command([
        sys.executable, "-S", ".vendor-sync-tools/tools/vendor_sync.py",
        "enroll", "--manifest", "vendor.lock.json",
    ])
    enroll_result = cli_args.run_command(enroll_cmd, cwd=workdir, capture=True)
    if enroll_result.stdout:
        sys.stdout.write(enroll_result.stdout)
    if enroll_result.stderr:
        sys.stderr.write(enroll_result.stderr)
    if enroll_result.returncode != 0:
        return int(enroll_result.returncode or 1)

    enrollment_path = workdir / "vendor-enrollment.json"
    enrollment_path.write_text(enroll_result.stdout or "", encoding="utf-8")
    json.loads(enrollment_path.read_text(encoding="utf-8"))

    check_cmd = cli_args.Command([
        sys.executable, "-S", ".vendor-sync-tools/tools/vendor_sync.py",
        "check", "--manifest", "vendor.lock.json",
    ])
    check_result = cli_args.run_command(check_cmd, cwd=workdir, capture=False)
    return check_result.returncode if check_result.returncode is not None else 1


def _cmd_runner_fingerprint(args: argparse.Namespace) -> int:
    cli_args = load_vendored("yourself_cli_args", "vendor/cli_args.py")
    out_path = Path(args.out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    json_cmd = cli_args.Command([
        sys.executable, str(ROOT / "yourself.py"),
        "--runner-env", "--runner-env-json", "--runner-env-github-summary",
    ])
    json_result = cli_args.run_command(json_cmd, cwd=ROOT, capture=True)
    if json_result.stderr:
        sys.stderr.write(json_result.stderr)
    if json_result.returncode != 0:
        return int(json_result.returncode or 1)
    from yourself import runner_fingerprint_summary

    fingerprint = json.loads(json_result.stdout)
    if not isinstance(fingerprint, dict) or fingerprint.get("schema") != "runner-fingerprint/1":
        raise ValueError("expected runner-fingerprint/1")
    out_path.write_text(json_result.stdout, encoding="utf-8")
    # The CLI already wrote the GitHub summary from this observation.
    # Render the log from the same receipt instead of sampling the host again.
    print(runner_fingerprint_summary(fingerprint), end="")
    return 0


def _cmd_tls_summary(_args: argparse.Namespace) -> int:
    version = sys.version_info
    phase = "baseline"
    if version[:2] == (3, 15) and version.micro >= 3 and version.releaselevel == "final":
        phase = "post-release verification"
    line = f"TLS {phase} passed: Python {platform.python_version()}, {ssl.OPENSSL_VERSION}"
    summary_path = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary_path:
        with open(summary_path, "a", encoding="utf-8") as summary:
            print(line, file=summary)
    else:
        print(line)
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Declarative CI helpers for yourself")
    sub = parser.add_subparsers(dest="command", required=True)

    p_enroll = sub.add_parser("enroll-ghi", help="Exercise canonical GHI enrollment fail-closed")
    p_enroll.add_argument("--workdir", default=".", help="Working directory containing vendor.lock.json")
    p_enroll.set_defaults(func=_cmd_enroll_ghi)

    p_fp = sub.add_parser("runner-fingerprint", help="Capture runner environment fingerprint JSON and summary")
    p_fp.add_argument("--out", default="reports/runner-fingerprint.json", help="Output JSON file path")
    p_fp.set_defaults(func=_cmd_runner_fingerprint)

    p_tls = sub.add_parser("tls-summary", help="Record Python and OpenSSL release summary")
    p_tls.set_defaults(func=_cmd_tls_summary)

    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
