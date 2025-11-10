import os
from typing import Optional, Dict, Any, List, Tuple

import requests


class Translator:
    def __init__(self) -> None:
        # Preferred provider; we will still cascade on failure
        self.provider = os.getenv("TRANSLATOR_PROVIDER", "google_cloud").lower()
        self._google_client = None
        self._deepl_client = None

        # Try to init Google Cloud client (ADC via GOOGLE_APPLICATION_CREDENTIALS)
        try:
            from google.cloud import translate_v2 as translate  # type: ignore

            self._google_client = translate.Client()
        except Exception:
            self._google_client = None

        # Try init DeepL if key present
        try:
            import deepl  # type: ignore

            api_key = os.getenv("DEEPL_API_KEY", "")
            if api_key:
                self._deepl_client = deepl.Translator(api_key)
        except Exception:
            self._deepl_client = None

        # googletrans fallback init lazily
        self._gt = None

    def _translate_google_cloud(self, text: str) -> Tuple[Optional[str], Optional[str]]:
        if not self._google_client:
            return None, "No Google Cloud client"
        try:
            result = self._google_client.translate(text, target_language="en")
            return result.get("translatedText", ""), None
        except Exception as e:  # noqa: BLE001
            return None, str(e)

    def _translate_google_http(self, text: str) -> Tuple[Optional[str], Optional[str]]:
        # Accept multiple env var names for the API key
        api_key = (
            os.getenv("GOOGLE_TRANSLATE_API_KEY")
            or os.getenv("TRANSLATE_API_KEY")
            or os.getenv("GOOGLE_API_KEY")
            or ""
        )
        if not api_key:
            return None, "No GOOGLE_TRANSLATE_API_KEY"
        try:
            url = "https://translation.googleapis.com/language/translate/v2"
            resp = requests.post(url, params={"key": api_key}, data={"q": text, "target": "en"}, timeout=60)
            resp.raise_for_status()
            data = resp.json()
            translated = data.get("data", {}).get("translations", [{}])[0].get("translatedText", "")
            return translated, None
        except Exception as e:  # noqa: BLE001
            return None, str(e)

    def _translate_deepl(self, text: str) -> Tuple[Optional[str], Optional[str]]:
        if not self._deepl_client:
            return None, "No DeepL client"
        try:
            translated_result = self._deepl_client.translate_text(text, target_lang="EN-GB")
            return translated_result.text, None
        except Exception as e:  # noqa: BLE001
            return None, str(e)

    def _translate_googletrans(self, text: str) -> Tuple[Optional[str], Optional[str]]:
        try:
            if self._gt is None:
                from googletrans import Translator as GTTranslator  # type: ignore

                self._gt = GTTranslator()
            translated_obj = self._gt.translate(text, dest="en")
            return getattr(translated_obj, "text", ""), None
        except Exception as e:  # noqa: BLE001
            return None, str(e)

    def translate_to_english(self, text: str, source_lang_hint: Optional[str] = None) -> Dict[str, Any]:
        if not text.strip():
            return {"success": True, "translated": "", "provider": self.provider, "error": None}

        # Provider order: google_cloud → google_http → deepl → googletrans
        providers: List[str] = ["google_cloud", "google_http", "deepl", "googletrans"]
        # If user explicitly selected one, start with it but still fall back
        if self.provider in providers:
            providers.remove(self.provider)
            providers.insert(0, self.provider)

        errors: Dict[str, str] = {}
        for prov in providers:
            if prov == "google_cloud":
                out, err = self._translate_google_cloud(text)
                if out is not None:
                    return {"success": True, "translated": out, "provider": prov, "error": None}
                errors[prov] = err or "unknown"
            elif prov == "google_http":
                out, err = self._translate_google_http(text)
                if out is not None:
                    return {"success": True, "translated": out, "provider": prov, "error": None}
                errors[prov] = err or "unknown"
            elif prov == "deepl":
                out, err = self._translate_deepl(text)
                if out is not None:
                    return {"success": True, "translated": out, "provider": prov, "error": None}
                errors[prov] = err or "unknown"
            elif prov == "googletrans":
                out, err = self._translate_googletrans(text)
                if out is not None:
                    return {"success": True, "translated": out, "provider": prov, "error": None}
                errors[prov] = err or "unknown"

        return {"success": False, "translated": text, "provider": ",".join(providers), "error": str(errors)}


