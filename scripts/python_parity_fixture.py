"""Produce deterministic public output for the Python version comparison."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import yourself


def main():
    facts = {
        "os": {"system": "Fixture | <offline>"},
        "runtime": {"version": "固定"},
        "host": {"name": "example\nfixture"},
    }
    values = (
        "", "*", "localhost,127.0.0.0/8", "::1/128",
        "::1%lo/128", "fe80::%eth0/64", "::1%lo/129",
    )
    # Deterministic mocked OS counters exercise the new API on both versions.
    from types import SimpleNamespace
    from unittest.mock import patch
    rss = {}
    usage = {}
    resource = SimpleNamespace(RUSAGE_SELF=0, RUSAGE_CHILDREN=-1,
                               getrusage=lambda who: SimpleNamespace(ru_maxrss=123 if who == 0 else 456,
                                                                    ru_utime=0.25, ru_stime=0.5))
    with patch.dict(sys.modules, {"resource": resource}):
        for platform, scale in (("linux", 1024), ("darwin", 1), ("win32", None)):
            with patch.object(sys, "platform", platform):
                for scope, expected in (("self", 123), ("waited_children", 456)):
                    record = yourself.process_peak_rss(scope=scope)
                    assert record["measured"] is (scale is not None)
                    assert record["peak_rss_bytes"] == (None if scale is None else expected * scale)
                    rss[platform + "/" + scope] = record
                    if scale is not None:
                        combined = yourself.process_usage(scope=scope)
                        assert combined["cpu"]["cpu_seconds"] == 0.75
                        assert combined["peak_rss"]["peak_rss_bytes"] == expected * scale
                        usage[platform + "/" + scope] = combined
    from tempfile import TemporaryDirectory
    with TemporaryDirectory() as directory:
        root = Path(directory)
        (root / "self").mkdir()
        (root / "self" / "status").write_bytes(b"VmRSS:\t123 kB\nVmHWM: 456 kB\n")
        resident = {}
        for platform in ("linux", "darwin", "win32"):
            with patch.object(sys, "platform", platform):
                result = yourself.process_resident_rss(proc_root=root)
                assert result["measured"] is (platform == "linux")
                assert result["resident_rss_bytes"] == (123 * 1024 if platform == "linux" else None)
                resident[platform] = result
    with TemporaryDirectory() as directory:
        root = Path(directory)
        (root / "123").mkdir()
        (root / "123" / "stat").write_bytes(
            b"123 (fixture ) name) S 0" + b" 0" * 19 + b" 3\n")
        with patch.object(sys, "platform", "linux"), \
             patch.object(yourself.os, "sysconf", return_value=4096, create=True):
            snapshot = yourself.process_rss_snapshot(proc_root=root)
            assert snapshot["rows"] == [{"pid": 123, "ppid": 0, "resident_rss_bytes": 12288}]
            assert snapshot["complete"]
    with TemporaryDirectory() as directory:
        root = Path(directory)
        (root / "memory.current").write_bytes(b"0\n")
        (root / "cpu.max").write_bytes(b"max 100000\n")
        cgroup = yourself.cgroup_v2_facts(root, fields=("memory.current", "cpu.max", "memory.peak"))
        assert cgroup["memory.current"] == {"ok": True, "value": 0}
        assert cgroup["cpu.max"]["value"] == {"quota_usec": None, "period_usec": 100000}
        assert cgroup["memory.peak"] == {"ok": False, "reason": "FileNotFoundError"}
    output = {
        "cgroup_v2": cgroup,
        "process_rss_snapshot": snapshot,
        "process_resident_rss": resident,
        "process_peak_rss": rss,
        "process_usage": usage,
        "no_proxy": {value: yourself.no_proxy_covers(value) for value in values},
        "report_json": yourself.to_json(facts),
        "report_markdown": yourself.to_markdown(facts),
    }
    print(yourself.to_json(output), end="")


if __name__ == "__main__":
    main()
