import os
import sys
import json
from io import BytesIO
import requests


def preprocess(path: str, max_dim: int = 2200) -> bytes:
    try:
        from PIL import Image, ImageOps, ImageEnhance, ImageFilter  # type: ignore
    except Exception:
        return b""
    try:
        with Image.open(path) as im:
            if im.mode not in ("RGB", "L"):
                im = im.convert("RGB")
            w, h = im.size
            if max(w, h) > max_dim:
                s = max_dim / float(max(w, h))
                im = im.resize((int(w * s), int(h * s)))
            im = im.convert("L")
            im = ImageOps.autocontrast(im)
            im = ImageEnhance.Contrast(im).enhance(1.6)
            im = ImageFilter.UnsharpMask(radius=1, percent=150)
            for q in (90, 80, 70, 60):
                bio = BytesIO()
                im.save(bio, format="JPEG", quality=q, optimize=True)
                data = bio.getvalue()
                if len(data) <= 1024 * 1024:
                    return data
            return data
    except Exception:
        return b""


def ocr_bytes(api_key: str, name: str, data: bytes, is_table: bool, engine: int) -> str:
    url = "https://api.ocr.space/parse/image"
    files = {"file": (name, data)}
    payload = {
        "apikey": api_key,
        "language": "eng",
        "OCREngine": engine,
        "isTable": is_table,
        "scale": True,
        "detectOrientation": True,
    }
    r = requests.post(url, files=files, data=payload, timeout=120)
    txt = ""
    if r.status_code == 200:
        try:
            js = r.json()
            for pr in js.get("ParsedResults", []) or []:
                txt += (pr.get("ParsedText") or "") + "\n"
        except Exception:
            pass
    return txt.strip()


def main() -> None:
    if len(sys.argv) < 3:
        print("Usage: python services/ocr_single.py <image_path> <API_KEY>")
        sys.exit(1)
    image_path = sys.argv[1]
    api_key = sys.argv[2]
    if not os.path.isfile(image_path):
        print("Image not found:", image_path)
        sys.exit(1)

    # Prepare variants
    with open(image_path, "rb") as f:
        raw = f.read()
    pre = preprocess(image_path)
    variants = [(os.path.basename(image_path), raw)]
    if pre:
        variants.append((os.path.splitext(os.path.basename(image_path))[0] + "_pre.jpg", pre))

    best_text = ""
    best_desc = ""
    for name, data in variants:
        for is_table in (True, False):
            for engine in (2, 1):
                txt = ocr_bytes(api_key, name, data, is_table, engine)
                if len(txt) > len(best_text):
                    best_text = txt
                    best_desc = f"name={name}, isTable={is_table}, engine={engine}"

    out_dir = os.path.join(os.path.dirname(__file__), "ocr_text")
    os.makedirs(out_dir, exist_ok=True)
    base = os.path.basename(image_path).replace(" ", "_")
    out_path = os.path.join(out_dir, f"{os.path.splitext(base)[0]}_single.txt")
    with open(out_path, "w", encoding="utf-8") as f:
        f.write(best_text)

    print("Best variant:", best_desc)
    print(best_text)


if __name__ == "__main__":
    main()



