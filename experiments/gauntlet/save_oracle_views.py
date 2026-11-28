"""Capture independent UIA and screenshot views of the Gauntlet fixture."""
from __future__ import annotations

import argparse
import json
from io import BytesIO
from pathlib import Path
import subprocess

ACK = "保存しました"


def capture(window, output: Path, checkpoint: str) -> dict:
    """Read two controls through UIA and crop the same screen regions by fixture geometry."""
    import win32gui
    from PIL import ImageGrab

    handle = window.wrapper_object().handle
    if win32gui.GetForegroundWindow() != handle:
        window.set_focus()
    if win32gui.GetForegroundWindow() != handle:
        raise RuntimeError("Gauntlet must be in the foreground for a screen capture")
    field = window.child_window(auto_id="txtName", control_type="Edit").wrapper_object()
    labels = [label for label in window.descendants(control_type="Text")
              if label.element_info.automation_id == "lblStatus"]
    if len(labels) > 1:
        raise RuntimeError("Gauntlet status label is ambiguous")
    uia = {"input": field.get_value(), "status": labels[0].window_text() if labels else None}

    _, _, width, height = win32gui.GetClientRect(handle)
    origin_x, origin_y = win32gui.ClientToScreen(handle, (0, 0))
    image = ImageGrab.grab((origin_x, origin_y, origin_x + width, origin_y + height))
    if win32gui.GetForegroundWindow() != handle:
        raise RuntimeError("Gauntlet lost foreground during screen capture")
    crops = {}
    for name, bounds in {"input": (15, 15, 307, 36), "status": (10, 91, 308, 122)}.items():
        x0, y0, x1, y1 = bounds
        crop = image.crop((round(x0 * width / 320), round(y0 * height / 126),
                           round(x1 * width / 320), round(y1 * height / 126)))
        path = output / f"{checkpoint}-{name}.png"
        crop.resize((crop.width * 4, crop.height * 4)).save(path)
        crops[name] = path.name
    return {"uia": uia, "crops": crops}


def classify(view: dict, expected: str) -> str:
    """A visible acknowledgement validates only the screen-level expectation."""
    status = view["status"]
    value = view["input"]
    if status is None or "".join(status.split()) != ACK:
        return "unobserved"
    if not value:
        return "unobserved"
    return "ack_matches_input" if value.strip() == expected else "ack_input_mismatch"


def ink_image(path: Path) -> bytes | None:
    """Trim uniform fixture backgrounds and give OCR a white margin."""
    from PIL import Image, ImageOps

    with Image.open(path) as image:
        mask = image.convert("L").point(lambda shade: 255 if shade < 110 else 0)
    bounds = mask.getbbox()
    if bounds is None:
        return None
    text = ImageOps.expand(ImageOps.invert(mask.crop(bounds)), border=24, fill=255)
    buffer = BytesIO()
    text.save(buffer, format="PNG")
    return buffer.getvalue()


def ocr_view(crops: dict, base: Path, binary: Path, data: Path, *, preprocess=False) -> dict:
    view = {}
    for field, lang in (("input", "eng"), ("status", "jpn")):
        path = base / crops[field]
        image = ink_image(path) if preprocess else None
        if preprocess and image is None:
            view[field] = ""
            continue
        result = subprocess.run(
            [str(binary), "stdin" if preprocess else str(path), "stdout", "--tessdata-dir", str(data),
             "-l", lang, "--psm", "7"], input=image, capture_output=True, timeout=15,
        )
        if result.returncode != 0:
            raise RuntimeError(result.stderr.decode("utf-8", errors="replace").strip())
        view[field] = result.stdout.decode("utf-8").strip()
    return view


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    parser.add_argument("--tesseract", type=Path, required=True)
    parser.add_argument("--tessdata", type=Path, required=True)
    args = parser.parse_args()
    for path in sorted(args.directory.glob("*.oracle.json")):
        record = json.loads(path.read_text(encoding="utf-8"))
        if "views" not in record:
            continue
        expected = record["expected"]["value"]
        report = {"scenario": record["scenario"], "ledger_verdict": record["verdict"]}
        for checkpoint, capture_record in record["views"].items():
            uia = capture_record["uia"]
            ocr = ocr_view(capture_record["crops"], path.parent, args.tesseract, args.tessdata)
            trimmed = ocr_view(capture_record["crops"], path.parent, args.tesseract, args.tessdata, preprocess=True)
            report[checkpoint] = {
                "uia": uia, "ocr": ocr, "ocr_trimmed": trimmed,
                "uia_verdict": classify(uia, expected), "ocr_verdict": classify(ocr, expected),
                "ocr_trimmed_verdict": classify(trimmed, expected),
            }
        print(json.dumps(report, ensure_ascii=False))


if __name__ == "__main__":
    main()
