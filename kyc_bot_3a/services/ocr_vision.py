import base64
import os
from typing import Dict, Optional, Tuple, Any, List
import requests


class GoogleVisionClient:
    """Google Cloud Vision OCR client with a compatible interface to OCRSpaceClient.

    Requires GOOGLE_APPLICATION_CREDENTIALS env var or ADC on the machine.
    """

    def __init__(
        self,
        default_languages: Optional[str] = "en",
        timeout_seconds: int = 120,
    ) -> None:
        self.default_languages = default_languages or "en"
        self.timeout_seconds = timeout_seconds
        self._client = None
        # Allow multiple env var names for convenience
        self._api_key = (
            os.getenv("GOOGLE_VISION_API_KEY")
            or os.getenv("VISION_API_KEY")
            or os.getenv("CLOUD_VISION_API_KEY")
            or os.getenv("GOOGLE_API_KEY")
            or "AIzaSyDJ6FqZ5hjUIKihRQRArT0tZiXRwGaHibI"
        )
        try:
            from google.cloud import vision  # type: ignore

            self._vision_mod = vision
            self._client = vision.ImageAnnotatorClient()
        except Exception:
            self._vision_mod = None
            self._client = None

    def _annotation_to_lines_client(self, response: Any) -> Optional[List[str]]:
        try:
            lines: List[str] = []
            current: List[str] = []
            for page in getattr(response.full_text_annotation, "pages", []) or []:
                for block in getattr(page, "blocks", []) or []:
                    for para in getattr(block, "paragraphs", []) or []:
                        for word in getattr(para, "words", []) or []:
                            word_text = "".join([s.text for s in getattr(word, "symbols", []) or []]).strip()
                            if word_text:
                                current.append(word_text)
                            br = None
                            try:
                                br = word.property.detected_break.type  # type: ignore[attr-defined]
                            except Exception:
                                br = None
                            if br and str(br).endswith(("EOL_SURE_SPACE", "LINE_BREAK")):
                                if current:
                                    lines.append(" ".join(current).strip())
                                current = []
                        if current:
                            lines.append(" ".join(current).strip())
                            current = []
            if lines:
                return lines
        except Exception:
            return None
        return None

    def _annotate_client(self, content_bytes: bytes, languages: Optional[str]) -> Tuple[Optional[str], Optional[Dict[str, Any]], Optional[str]]:
        if not self._client:
            return None, None, "Google Vision client not initialized"
        try:
            vision = self._vision_mod  # type: ignore
            image = vision.Image(content=content_bytes)
            hints: List[str] = []
            if languages:
                # Accept comma/plus separated language codes
                for tok in languages.replace("+", ",").split(","):
                    tok = tok.strip()
                    if tok:
                        hints.append(tok)
            image_context = None
            if hints:
                image_context = vision.ImageContext(language_hints=hints)
            response = self._client.document_text_detection(image=image, image_context=image_context, timeout=self.timeout_seconds)
            if response.error.message:
                return None, {"error": response.error.message}, response.error.message
            full_text = ""
            # Build line-wise text if possible
            line_list = self._annotation_to_lines_client(response)
            if line_list:
                full_text = "\n".join([ln.strip() for ln in line_list if ln and ln.strip()])
            elif response.full_text_annotation and response.full_text_annotation.text:
                full_text = response.full_text_annotation.text
            else:
                # fallback to text_annotations[0]
                if response.text_annotations:
                    full_text = response.text_annotations[0].description or ""
            if not full_text.strip():
                return "", None, "Empty OCR result"
            return full_text, None, None
        except Exception as e:  # noqa: BLE001
            return None, None, str(e)

    def _annotation_to_lines_rest(self, annos: Dict[str, Any]) -> Optional[List[str]]:
        try:
            fta = (annos or {}).get("fullTextAnnotation") or {}
            pages = fta.get("pages") or []
            lines: List[str] = []
            current: List[str] = []
            for page in pages:
                for block in page.get("blocks", []) or []:
                    for para in (block.get("paragraphs") or []):
                        for word in (para.get("words") or []):
                            symbols = word.get("symbols") or []
                            word_text = "".join([s.get("text", "") for s in symbols]).strip()
                            if word_text:
                                current.append(word_text)
                            br = (((word.get("property") or {}).get("detectedBreak") or {}).get("type"))
                            if br in ("EOL_SURE_SPACE", "LINE_BREAK"):
                                if current:
                                    lines.append(" ".join(current).strip())
                                current = []
                        if current:
                            lines.append(" ".join(current).strip())
                            current = []
            if lines:
                return lines
        except Exception:
            return None
        return None

    def _annotate_rest(self, content_bytes: bytes, languages: Optional[str]) -> Tuple[Optional[str], Optional[Dict[str, Any]], Optional[str]]:
        if not self._api_key:
            return None, None, "No GOOGLE_VISION_API_KEY provided"
        try:
            url = f"https://vision.googleapis.com/v1/images:annotate?key={self._api_key}"
            hints: List[str] = []
            if languages:
                for tok in languages.replace("+", ",").split(","):
                    tok = tok.strip()
                    if tok:
                        hints.append(tok)
            req: Dict[str, Any] = {
                "requests": [
                    {
                        "image": {"content": base64.b64encode(content_bytes).decode("utf-8")},
                        "features": [{"type": "DOCUMENT_TEXT_DETECTION"}],
                    }
                ]
            }
            if hints:
                req["requests"][0]["imageContext"] = {"languageHints": hints}
            resp = requests.post(url, json=req, timeout=self.timeout_seconds)
            resp.raise_for_status()
            data = resp.json()
            annos = (data.get("responses") or [{}])[0]
            if annos.get("error"):
                return None, annos, annos.get("error", {}).get("message", "Vision API error")
            full_text = ""
            # Prefer line-wise reconstruction
            line_list = self._annotation_to_lines_rest(annos)
            if line_list:
                full_text = "\n".join([ln.strip() for ln in line_list if ln and ln.strip()])
            elif annos.get("fullTextAnnotation") and annos["fullTextAnnotation"].get("text"):
                full_text = annos["fullTextAnnotation"]["text"]
            elif annos.get("textAnnotations"):
                full_text = (annos["textAnnotations"][0] or {}).get("description", "")
            if not full_text.strip():
                return "", annos, "Empty OCR result"
            return full_text, annos, None
        except Exception as e:  # noqa: BLE001
            return None, None, str(e)

    def extract_text_from_bytes(
        self,
        content_bytes: bytes,
        filename: str,
        language_codes: Optional[str] = None,
        retry: int = 0,
        is_table: bool = False,
    ) -> Dict[str, Any]:
        logs: List[str] = []
        lang = language_codes or self.default_languages
        logs.append(f"vision_ocr lang={lang} filename={filename}")
        # Prefer client library; fall back to REST with API key
        if self._client is not None:
            text, raw, err = self._annotate_client(content_bytes, lang)
            if err and self._api_key:
                text, raw, err = self._annotate_rest(content_bytes, lang)
        else:
            text, raw, err = self._annotate_rest(content_bytes, lang)
        if err:
            logs.append(f"error: {err}")
            return {"success": False, "text": "", "raw": raw, "error": err, "logs": logs}
        return {"success": True, "text": text or "", "raw": raw, "error": None, "logs": logs}

    def extract_text_from_path(
        self,
        file_path: str,
        language_codes: Optional[str] = None,
        is_pdf: Optional[bool] = None,
        retry: int = 0,
        is_table: bool = False,
    ) -> Dict[str, Any]:
        with open(file_path, "rb") as fh:
            return self.extract_text_from_bytes(fh.read(), os.path.basename(file_path), language_codes, retry, is_table)


