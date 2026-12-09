#!/usr/bin/env python3
"""Offline POC benchmark for three remote Qwen-compatible model IDs.

This script does not modify the production request path. It recursively reads
JPEG images from the class subfolders of a labeled dataset, sends one request per
model/image to the explicitly supplied endpoint, and writes one CSV per model to
an output directory outside the repository.

Ground truth is the immediate class-folder name, mapped to a benchmark label.
The same mapping is applied to model predictions before accuracy is computed.
"""

from __future__ import annotations

import argparse
import ast
import base64
import csv
import io
import json
import math
import os
import time
import urllib.request
from pathlib import Path
from typing import Any, Optional

IMAGE_SUFFIXES = frozenset({".jpg", ".jpeg"})
REPO_ROOT = Path(__file__).resolve().parents[3]

# Class-folder name (lowercase) -> benchmark label. Also applied to model predictions.
CLASS_TO_LABEL = {
    "cardboard": "paper_cardboard",
    "paper": "paper_cardboard",
    "glass": "glass",
    "metal": "metal",
    "pet": "pet_bottle",
    "other": "rdf_plastic_candidate",
    "trash": "general_waste",
}


class BenchmarkError(RuntimeError):
    pass


def outside_repo(path: Path, option: str) -> Path:
    resolved = path.expanduser().resolve()
    try:
        resolved.relative_to(REPO_ROOT)
    except ValueError:
        return resolved
    raise BenchmarkError(f"{option} must be outside the repository")


def collect_images(images_dir: Path) -> list[Path]:
    """Recursively collect JPEGs. Each must sit directly inside a mapped class folder."""
    if not images_dir.is_dir():
        raise BenchmarkError("images directory is missing or not a directory")
    images = sorted(p for p in images_dir.rglob("*") if p.is_file() and p.suffix.lower() in IMAGE_SUFFIXES)
    if not images:
        raise BenchmarkError("images directory contains no supported JPEG images")
    for image in images:
        if image.parent == images_dir:
            raise BenchmarkError("image found directly in the root directory; expected a class subfolder")
        if image.parent.name.lower() not in CLASS_TO_LABEL:
            raise BenchmarkError(f"unmapped class folder: {image.parent.name}")
    return images


def image_key(image: Path) -> str:
    """Stable CSV key: class folder plus file name (relative, never an absolute path)."""
    return f"{image.parent.name}/{image.name}"


def ground_truth(image: Path) -> str:
    return CLASS_TO_LABEL[image.parent.name.lower()]


def map_label(value: str) -> str:
    stripped = value.strip()
    return CLASS_TO_LABEL.get(stripped.lower(), stripped)


def image_format_counts(images: list[Path]) -> dict[str, int]:
    counts: dict[str, int] = {}
    for image in images:
        suffix = image.suffix.lower().lstrip(".")
        counts[suffix] = counts.get(suffix, 0) + 1
    return dict(sorted(counts.items()))


def class_counts(images: list[Path]) -> dict[str, int]:
    counts: dict[str, int] = {}
    for image in images:
        label = ground_truth(image)
        counts[label] = counts.get(label, 0) + 1
    return dict(sorted(counts.items()))


def production_prompt() -> str:
    app_path = REPO_ROOT / "Backend" / "internal_api" / "app.py"
    tree = ast.parse(app_path.read_text(encoding="utf-8"))
    for node in tree.body:
        if isinstance(node, ast.Assign) and any(
            isinstance(target, ast.Name) and target.id == "PROMPT" for target in node.targets
        ):
            value = ast.literal_eval(node.value)
            if isinstance(value, str):
                return value
    raise BenchmarkError("production PROMPT assignment not found")


def resize_image(path: Path, max_side: int) -> bytes:
    try:
        from PIL import Image
    except ImportError as exc:
        raise BenchmarkError("Pillow is not installed; install it only in the POC environment") from exc
    raw = path.read_bytes()
    with Image.open(io.BytesIO(raw)) as source:
        source.load()
        image = source.convert("RGB")
        if max(image.size) > max_side:
            scale = max_side / max(image.size)
            image = image.resize(
                (max(1, round(image.width * scale)), max(1, round(image.height * scale))),
                Image.Resampling.LANCZOS,
            )
        output = io.BytesIO()
        image.save(output, format="JPEG", quality=85)
        return output.getvalue()


def request_payload(model: str, prompt: str, image_bytes: bytes) -> dict[str, Any]:
    image_url = "data:image/jpeg;base64," + base64.b64encode(image_bytes).decode("ascii")
    return {
        "model": model,
        "messages": [{
            "role": "user",
            "content": [
                {"type": "text", "text": prompt},
                {"type": "image_url", "image_url": {"url": image_url}},
            ],
        }],
        "stream": False,
        "temperature": 0,
        "response_format": {"type": "json_object"},
    }


def parse_prediction(body: dict[str, Any]) -> tuple[str, Optional[float]]:
    try:
        content = body["choices"][0]["message"]["content"]
        parsed = json.loads(content)
    except (KeyError, IndexError, TypeError, json.JSONDecodeError) as exc:
        raise BenchmarkError("model response was not valid JSON") from exc
    if not isinstance(parsed, dict):
        raise BenchmarkError("model response JSON was not an object")
    prediction = parsed.get("waste_category") or parsed.get("wasteType") or parsed.get("object_name_th")
    confidence = parsed.get("confidence")
    if not isinstance(prediction, str) or not prediction.strip():
        raise BenchmarkError("model response did not contain a prediction")
    if isinstance(confidence, bool) or not isinstance(confidence, (int, float)):
        confidence = None
    return prediction.strip(), confidence


def call_model(endpoint: str, api_key: str, model: str, prompt: str, image_bytes: bytes, timeout: float) -> dict[str, Any]:
    request = urllib.request.Request(
        endpoint.rstrip("/") + "/chat/completions",
        data=json.dumps(request_payload(model, prompt, image_bytes), ensure_ascii=False).encode("utf-8"),
        headers={
            "Content-Type": "application/json",
            **({"Authorization": f"Bearer {api_key}"} if api_key else {}),
            "Cache-Control": "no-cache, no-store",
            "Pragma": "no-cache",
            "X-Benchmark-Run-ID": "qwen-three-model-poc",
        },
        method="POST",
    )
    started = time.perf_counter()
    with urllib.request.urlopen(request, timeout=timeout) as response:
        body = json.loads(response.read().decode("utf-8"))
    latency_ms = round((time.perf_counter() - started) * 1000, 3)
    prediction, confidence = parse_prediction(body)
    return {"prediction": prediction, "confidence": confidence, "latency_ms": latency_ms}


def percentile(values: list[float], fraction: float) -> Optional[float]:
    if not values:
        return None
    ordered = sorted(values)
    return round(ordered[max(0, math.ceil(fraction * len(ordered)) - 1)], 3)


def accuracy(rows: list[dict[str, Any]], truth: Optional[dict[str, str]]) -> Optional[float]:
    if truth is None or not rows:
        return None
    return sum(map_label(row["prediction"]) == truth[row["filename"]] for row in rows) / len(rows)


def write_csv(path: Path, rows: list[dict[str, Any]]) -> None:
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=("filename", "prediction", "confidence", "latency_ms"))
        writer.writeheader()
        writer.writerows(rows)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--images-dir", required=True, help="labeled dataset root with class subfolders")
    parser.add_argument("--models", help="exactly three comma-separated model IDs")
    parser.add_argument("--api-url", default=os.environ.get("QWEN_API_URL"))
    parser.add_argument("--api-key", default=os.environ.get("QWEN_API_KEY", ""))
    parser.add_argument("--output-dir", help="must be outside the repository")
    parser.add_argument("--max-side", type=int, default=1024)
    parser.add_argument("--timeout", type=float, default=180)
    parser.add_argument("--count-only", action="store_true", help="scan and report counts; call no model")
    return parser


def main(argv: Optional[list[str]] = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        images = collect_images(Path(args.images_dir).expanduser().resolve())
        truth = {image_key(image): ground_truth(image) for image in images}
        print(f"images={len(images)}")
        print(f"formats={image_format_counts(images)}")
        print(f"mapped_class_counts={class_counts(images)}")
        if args.count_only:
            return 0

        if not args.models or not args.output_dir:
            raise BenchmarkError("--models and --output-dir are required unless --count-only is set")
        models = [model.strip() for model in args.models.split(",") if model.strip()]
        if len(models) != 3 or len(set(models)) != 3:
            raise BenchmarkError("--models must contain exactly three distinct model IDs")
        if not args.api_url:
            raise BenchmarkError("--api-url or QWEN_API_URL is required")
        if args.max_side <= 0 or args.timeout <= 0:
            raise BenchmarkError("--max-side and --timeout must be positive")
        output_dir = outside_repo(Path(args.output_dir), "--output-dir")
        output_dir.mkdir(parents=True, exist_ok=True)
        prompt = production_prompt()
        for model in models:
            rows = []
            for image in images:
                try:
                    result = call_model(args.api_url, args.api_key, model, prompt, resize_image(image, args.max_side), args.timeout)
                except Exception as exc:
                    raise BenchmarkError(f"benchmark request failed for model {model}: {type(exc).__name__}") from exc
                rows.append({"filename": image_key(image), **result})
            write_csv(output_dir / f"{model.replace('/', '_').replace(':', '_')}.csv", rows)
            latencies = [row["latency_ms"] for row in rows]
            acc = accuracy(rows, truth)
            print(f"model={model} images={len(rows)} p50_ms={percentile(latencies, .5)} p95_ms={percentile(latencies, .95)} accuracy={acc}")
    except BenchmarkError as exc:
        print(f"error: {exc}")
        return 2
    except OSError as exc:
        # OSError text usually embeds the file path; print only the exception type.
        print(f"error: file access failed ({type(exc).__name__})")
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
