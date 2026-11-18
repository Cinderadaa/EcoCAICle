#!/usr/bin/env python3
"""Summarize staged inference latency from backend log lines.

Usage: python summarize_latency.py /path/to/backend.log

The parser groups samples by the logged Qwen input source (for example,
``original_resized`` versus ``original``) and reports median and p95 in ms.
It never reads or emits image data.
"""

from __future__ import annotations

import argparse
import math
import re
from collections import defaultdict
from pathlib import Path
from typing import Iterable

STAGES = ("capture", "resize", "upload", "inference", "parse")
_STAGE_RE = re.compile(r"\b(capture|resize|upload|inference|parse)_ms=([0-9]+(?:\.[0-9]+)?)")
_SOURCE_RE = re.compile(r"\bsource=([^\s]+)")
_REQUEST_RE = re.compile(r"\brequest_id=([^\s]+)")


def parse_lines(lines: Iterable[str]) -> dict[str, dict[str, list[float]]]:
    materialized = list(lines)
    source_by_request: dict[str, str] = {}
    for line in materialized:
        request_match = _REQUEST_RE.search(line)
        source_match = _SOURCE_RE.search(line)
        if request_match and source_match:
            source_by_request[request_match.group(1)] = source_match.group(1)

    groups: dict[str, dict[str, list[float]]] = defaultdict(lambda: defaultdict(list))
    current_source = "unknown"
    for line in materialized:
        request_match = _REQUEST_RE.search(line)
        source_match = _SOURCE_RE.search(line)
        if source_match:
            current_source = source_match.group(1)
        elif request_match:
            current_source = source_by_request.get(request_match.group(1), "unknown")
        for stage, raw_value in _STAGE_RE.findall(line):
            groups[current_source][stage].append(float(raw_value))
    return {source: dict(stages) for source, stages in groups.items()}


def percentile(values: list[float], fraction: float) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    rank = max(1, math.ceil(fraction * len(ordered)))
    return ordered[rank - 1]


def summarize(groups: dict[str, dict[str, list[float]]]) -> str:
    rows: list[str] = []
    for source in sorted(groups):
        rows.append(f"source={source}")
        for stage in STAGES:
            values = groups[source].get(stage, [])
            if not values:
                continue
            median = percentile(values, 0.50)
            p95 = percentile(values, 0.95)
            rows.append(f"  {stage}: n={len(values)} median_ms={median:g} p95_ms={p95:g}")
    return "\n".join(rows)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("log_file", type=Path)
    args = parser.parse_args()
    print(summarize(parse_lines(args.log_file.read_text(encoding="utf-8").splitlines())))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
