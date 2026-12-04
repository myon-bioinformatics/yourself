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
    output = {
        "no_proxy": {value: yourself.no_proxy_covers(value) for value in values},
        "report_json": yourself.to_json(facts),
        "report_markdown": yourself.to_markdown(facts),
    }
    print(yourself.to_json(output), end="")


if __name__ == "__main__":
    main()
