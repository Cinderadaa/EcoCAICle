#!/usr/bin/env python3
"""Standalone COCO-person detector POC.

This script is intentionally outside the production inference flow. It imports
Ultralytics lazily, never stores weights in the repository, and writes results
only to explicitly supplied paths outside the repository.
"""

from __future__ import annotations

import argparse
import csv
import importlib
import math
import os
import statistics
import time
from pathlib import Path
from typing import Any, Callable, Iterable, Optional

IMAGE_SUFFIXES = frozenset({".jpg", ".jpeg", ".png", ".webp", ".bmp"})
CSV_FIELDS = ("filename", "has_person", "detected_person", "max_confidence", "latency_ms")
REPO_ROOT = Path(__file__).resolve().parents[2]


class PocError(RuntimeError):
    """Expected POC input/runtime error with a user-facing message."""


def _outside_repo(path: Path, option: str) -> Path:
    resolved = path.expanduser().resolve()
    try:
        resolved.relative_to(REPO_ROOT)
    except ValueError:
        return resolved
    raise PocError(f"{option} must be outside the repository")


def parse_bool(value: str) -> bool:
    normalized = value.strip().lower()
    if normalized in {"1", "true", "yes", "y"}:
        return True
    if normalized in {"0", "false", "no", "n"}:
        return False
    raise ValueError("has_person must be one of 0/1, true/false, yes/no")


def load_labels(labels_path: Path, image_names: set[str]) -> dict[str, bool]:
    labels: dict[str, bool] = {}
    try:
        with labels_path.open(newline="", encoding="utf-8") as handle:
            reader = csv.DictReader(handle)
            if reader.fieldnames != ["filename", "has_person"]:
                raise PocError("labels CSV must have exactly: filename,has_person")
            for row in reader:
                filename = (row.get("filename") or "").strip()
                if not filename:
                    raise PocError("labels CSV contains an empty filename")
                if filename in labels:
                    raise PocError("labels CSV contains duplicate filenames")
                try:
                    labels[filename] = parse_bool(row.get("has_person") or "")
                except ValueError as exc:
                    raise PocError(f"invalid has_person value in labels CSV: {exc}") from exc
    except OSError as exc:
        raise PocError(f"could not read labels CSV: {type(exc).__name__}") from exc

    missing = image_names - labels.keys()
    extra = labels.keys() - image_names
    if missing:
        raise PocError(f"labels CSV is missing {len(missing)} image label(s)")
    if extra:
        raise PocError(f"labels CSV contains {len(extra)} file(s) not found in images directory")
    return labels


def image_files(images_dir: Path) -> list[Path]:
    if not images_dir.is_dir():
        raise PocError("images directory does not exist or is not a directory")
    files = sorted(
        item for item in images_dir.iterdir()
        if item.is_file() and item.suffix.lower() in IMAGE_SUFFIXES
    )
    if not files:
        raise PocError("images directory contains no supported image files")
    return files


def _values(value: Any) -> list[float]:
    if value is None:
        return []
    if hasattr(value, "detach"):
        value = value.detach().cpu()
    if hasattr(value, "tolist"):
        value = value.tolist()
    if isinstance(value, (list, tuple)):
        return [float(item) for item in value]
    return [float(value)]


def _person_confidences(result: Any) -> list[float]:
    boxes = getattr(result, "boxes", None)
    if boxes is None:
        return []
    classes = _values(getattr(boxes, "cls", None))
    confidences = _values(getattr(boxes, "conf", None))
    return [confidence for class_id, confidence in zip(classes, confidences) if int(class_id) == 0]


def detect_person(model: Any, image_path: Path, confidence_floor: float) -> tuple[bool, Optional[float], float, Any]:
    started = time.perf_counter()
    try:
        predictions = model.predict(source=str(image_path), conf=confidence_floor, verbose=False)
    except Exception as exc:
        raise PocError(f"detector inference failed: {type(exc).__name__}") from exc
    latency_ms = round((time.perf_counter() - started) * 1000, 3)
    results = list(predictions or [])
    confidences = [confidence for result in results for confidence in _person_confidences(result)]
    max_confidence = max(confidences) if confidences else None
    return bool(confidences), max_confidence, latency_ms, results[0] if results else None


def load_person_model(weights: Path, model_factory: Optional[Callable[[str], Any]] = None) -> Any:
    if not weights.is_file():
        raise PocError("weights file does not exist")
    if model_factory is None:
        try:
            ultralytics = importlib.import_module("ultralytics")
            model_factory = getattr(ultralytics, "YOLO")
        except (ImportError, AttributeError) as exc:
            raise PocError(
                "Ultralytics is not installed. Install it only in an external POC environment; "
                "do not add it to this repository's requirements."
            ) from exc
    try:
        return model_factory(str(weights))
    except Exception as exc:
        raise PocError(f"could not load detector weights: {type(exc).__name__}") from exc


def percentile(values: Iterable[float], fraction: float) -> Optional[float]:
    ordered = sorted(float(value) for value in values)
    if not ordered:
        return None
    rank = max(1, math.ceil(fraction * len(ordered)))
    return round(ordered[rank - 1], 3)


def summarize(rows: list[dict[str, Any]]) -> dict[str, Optional[float]]:
    positives = [row for row in rows if row["has_person"]]
    negatives = [row for row in rows if not row["has_person"]]
    true_positive = sum(row["detected_person"] for row in positives)
    false_positive = sum(row["detected_person"] for row in negatives)
    latencies = [row["latency_ms"] for row in rows]
    return {
        "image_count": len(rows),
        "recall": (true_positive / len(positives)) if positives else None,
        "fpr": (false_positive / len(negatives)) if negatives else None,
        "p50_latency_ms": percentile(latencies, 0.50),
        "p95_latency_ms": percentile(latencies, 0.95),
    }


def write_results(output_csv: Path, rows: list[dict[str, Any]]) -> None:
    output_csv.parent.mkdir(parents=True, exist_ok=True)
    with output_csv.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=CSV_FIELDS)
        writer.writeheader()
        for row in rows:
            writer.writerow({field: row[field] for field in CSV_FIELDS})


def run(args: argparse.Namespace, model: Any = None) -> dict[str, Optional[float]]:
    images_dir = Path(args.images_dir).expanduser().resolve()
    output_csv = _outside_repo(Path(args.output_csv), "--output-csv")
    overlay_dir = _outside_repo(Path(args.overlay_dir), "--overlay-dir") if args.overlay_dir else None
    files = image_files(images_dir)
    labels = load_labels(Path(args.labels).expanduser().resolve(), {file.name for file in files})
    if model is None:
        model = load_person_model(Path(args.weights).expanduser().resolve())
    if overlay_dir:
        overlay_dir.mkdir(parents=True, exist_ok=True)

    rows: list[dict[str, Any]] = []
    for image_path in files:
        detected, max_confidence, latency_ms, result = detect_person(model, image_path, args.conf)
        if overlay_dir and result is not None:
            try:
                rendered = result.plot()
                output_path = overlay_dir / image_path.name
                from PIL import Image
                Image.fromarray(rendered).save(output_path)
            except Exception as exc:
                raise PocError(f"overlay rendering failed: {type(exc).__name__}") from exc
        rows.append({
            "filename": image_path.name,
            "has_person": int(labels[image_path.name]),
            "detected_person": int(detected),
            "max_confidence": "" if max_confidence is None else round(max_confidence, 6),
            "latency_ms": latency_ms,
        })
    write_results(output_csv, rows)
    return summarize(rows)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--images-dir", required=True)
    parser.add_argument("--weights", default=os.environ.get("YOLO_PERSON_WEIGHTS"))
    parser.add_argument("--conf", type=float, default=0.15)
    parser.add_argument("--labels", required=True, help="CSV with filename,has_person")
    parser.add_argument("--output-csv", required=True, help="must be outside the repository")
    parser.add_argument("--overlay-dir", help="optional output directory outside the repository")
    return parser


def main(argv: Optional[list[str]] = None) -> int:
    args = build_parser().parse_args(argv)
    if not args.weights:
        print("error: --weights or YOLO_PERSON_WEIGHTS is required")
        return 2
    if not 0 <= args.conf <= 1 or not math.isfinite(args.conf):
        print("error: --conf must be finite and between 0 and 1")
        return 2
    try:
        summary = run(args)
    except PocError as exc:
        print(f"error: {exc}")
        return 2
    print(f"images={summary['image_count']}")
    print(f"recall={summary['recall']}")
    print(f"fpr={summary['fpr']}")
    print(f"p50_latency_ms={summary['p50_latency_ms']}")
    print(f"p95_latency_ms={summary['p95_latency_ms']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
