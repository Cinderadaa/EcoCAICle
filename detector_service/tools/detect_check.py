"""Check the detector: draw boxes and write the padded crop that backend crop mode would send.

Run from a Mac through an SSH tunnel:
    ssh -N -L 8002:127.0.0.1:8002 <user>@<server>
    python detect_check.py photo.jpg

Requires Pillow. Writes boxed.png (boxes drawn) and crop.png (clean crop) to the
current directory. Nothing is sent to Qwen and nothing is stored by the backend.
"""
import io
import json
import math
import os
import sys
import urllib.request

from PIL import Image, ImageDraw

URL = os.environ.get("DETECTOR_URL", "http://127.0.0.1:8002/detect")
PADDING = float(os.environ.get("YOLO_CROP_PADDING", "0.10"))
CONFIDENCE = 0.50


def main(path):
    with open(path, "rb") as handle:
        data = handle.read()
    mime = "image/png" if path.lower().endswith(".png") else "image/jpeg"

    request = urllib.request.Request(URL, data=data, headers={"Content-Type": mime}, method="POST")
    with urllib.request.urlopen(request, timeout=10) as response:
        result = json.load(response)
    detections = result["detections"]
    eligible = len(detections) == 1 and detections[0]["confidence"] >= CONFIDENCE
    print(f"detections={len(detections)} eligible={eligible}")

    # Decode the same way the detector does: no EXIF transpose, RGB after load.
    clean = Image.open(io.BytesIO(data)).convert("RGB")
    boxed = clean.copy()
    draw = ImageDraw.Draw(boxed)
    for detection in detections:
        x1, y1, x2, y2 = detection["box_xyxy"]
        draw.rectangle([x1, y1, x2, y2], outline=(255, 0, 0), width=4)
        draw.text((x1 + 4, y1 + 4), f'{detection["confidence"]:.2f}', fill=(255, 0, 0))
    boxed.save("boxed.png")
    print("saved boxed.png")

    if not eligible:
        print("no crop: backend crop mode would send the original image to Qwen")
        return

    x1, y1, x2, y2 = detections[0]["box_xyxy"]
    pad_x, pad_y = PADDING * (x2 - x1), PADDING * (y2 - y1)
    box = (
        max(0, math.floor(x1 - pad_x)),
        max(0, math.floor(y1 - pad_y)),
        min(clean.width, math.ceil(x2 + pad_x)),
        min(clean.height, math.ceil(y2 + pad_y)),
    )
    clean.crop(box).save("crop.png")  # crop from the clean image, without red boxes
    print(f"crop box={box} saved crop.png")


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit("usage: python detect_check.py <image.jpg|image.png>")
    main(sys.argv[1])
