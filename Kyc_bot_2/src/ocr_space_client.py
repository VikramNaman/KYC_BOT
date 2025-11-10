import base64
import time
from typing import Dict, Any, Optional

from .config import get_config

try:
    import requests  # type: ignore
except Exception as exc:  # pragma: no cover
    raise RuntimeError(
        "The 'requests' package is required. Install with 'pip install -r requirements.txt'"
    ) from exc


class OCRSpaceClient:
    def __init__(self) -> None:
        self.config = get_config()

    def ocr_file(self, file_path: str, language: str = "eng") -> str:
        """
        Upload an image to Google Vision API and return the raw parsed text.
        """
        attempt = 0
        last_error: Optional[Exception] = None
        while attempt < self.config.max_retries:
            try:
                with open(file_path, "rb") as f:
                    content_b64 = base64.b64encode(f.read()).decode("utf-8")

                lang_hint = "en" if language.lower().startswith("en") else language
                request_body: Dict[str, Any] = {
                    "requests": [
                        {
                            "image": {"content": content_b64},
                            "features": [{"type": "DOCUMENT_TEXT_DETECTION"}],
                            "imageContext": {"languageHints": [lang_hint]},
                        }
                    ]
                }
                headers = {"Content-Type": "application/json"}
                url = f"{self.config.ocr_endpoint}?key={self.config.ocr_api_key}"
                response = requests.post(
                    url,
                    json=request_body,
                    headers=headers,
                    timeout=self.config.request_timeout_seconds,
                )
                response.raise_for_status()
                payload: Dict[str, Any] = response.json()

                # Handle top-level error
                if "error" in payload:
                    raise RuntimeError(f"Vision API error: {payload['error']}")

                responses = payload.get("responses") or []
                if not responses:
                    raise RuntimeError("Vision API returned no responses")

                first = responses[0]
                # Prefer full document text, fallback to first annotation
                full = (first.get("fullTextAnnotation") or {}).get("text")
                if full:
                    return full.strip()

                annotations = first.get("textAnnotations") or []
                if annotations:
                    desc = annotations[0].get("description")
                    if desc:
                        return desc.strip()

                # If API returned an error per response
                if "error" in first:
                    raise RuntimeError(f"Vision API response error: {first['error']}")

                return ""
            except Exception as e:  # noqa: BLE001
                last_error = e
                attempt += 1
                if attempt >= self.config.max_retries:
                    break
                time.sleep(self.config.retry_backoff_seconds * attempt)

        raise RuntimeError(f"OCR failed for {file_path}: {last_error}")




