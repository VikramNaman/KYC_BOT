import base64
import json
import os
import sys
import requests


def run(image_path: str, vision_key: str, translate_key: str) -> None:
    with open(image_path, "rb") as f:
        img_b64 = base64.b64encode(f.read()).decode("utf-8")

    vision_endpoint = f"https://vision.googleapis.com/v1/images:annotate?key={vision_key}"
    vision_body = {
        "requests": [
            {
                "image": {"content": img_b64},
                "features": [{"type": "TEXT_DETECTION"}],
            }
        ]
    }

    print("Detecting text via Google Vision API...")
    vr = requests.post(vision_endpoint, json=vision_body, timeout=120)
    vr.raise_for_status()
    vision_result = vr.json()

    if "responses" not in vision_result or not vision_result["responses"]:
        print("No response from Vision API.")
        return

    r = vision_result["responses"][0]
    detected_text = ""
    if "fullTextAnnotation" in r and "text" in r["fullTextAnnotation"]:
        detected_text = r["fullTextAnnotation"]["text"]
    elif "textAnnotations" in r and len(r["textAnnotations"]) > 0:
        detected_text = r["textAnnotations"][0]["description"]

    out_dir = os.path.join(os.path.dirname(__file__), "ocr_text")
    os.makedirs(out_dir, exist_ok=True)
    out_kn = os.path.join(out_dir, "unknown_page_013_google_kn.txt")
    out_en = os.path.join(out_dir, "unknown_page_013_google_en.txt")

    if not detected_text.strip():
        print("No text detected in image.")
        with open(out_kn, "w", encoding="utf-8") as f:
            f.write("")
        return

    print("\n--- Detected Text (Kannada, raw) ---\n")
    print(detected_text[:2000])
    with open(out_kn, "w", encoding="utf-8") as f:
        f.write(detected_text)

    if translate_key:
        translate_endpoint = f"https://translation.googleapis.com/language/translate/v2?key={translate_key}"
        translate_body = {
            "q": detected_text,
            "source": "kn",
            "target": "en",
            "format": "text",
        }
        print("\nTranslating detected text (kn -> en)...")
        tr = requests.post(translate_endpoint, json=translate_body, timeout=120)
        tr.raise_for_status()
        translate_result = tr.json()
        translated_text = ""
        if "data" in translate_result and "translations" in translate_result["data"]:
            translated_text = translate_result["data"]["translations"][0]["translatedText"]
        print("\n--- Translated Text (English) ---\n")
        print((translated_text or "")[:2000])
        with open(out_en, "w", encoding="utf-8") as f:
            f.write(translated_text or "")


def main() -> None:
    # Read keys from args for this specific run
    if len(sys.argv) < 3:
        print("Usage: python services/vision_translate_013.py <VISION_API_KEY> <TRANSLATE_API_KEY>")
        sys.exit(1)
    vision_key = sys.argv[1]
    translate_key = sys.argv[2]
    image_path = "/Users/namanvikram/Downloads/kyc_bot_3c/unknown_page_013.png"
    if not os.path.isfile(image_path):
        print("Image not found:", image_path)
        sys.exit(1)
    run(image_path, vision_key, translate_key)


if __name__ == "__main__":
    main()



