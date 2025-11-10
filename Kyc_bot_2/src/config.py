import os
from dataclasses import dataclass
from typing import Optional

try:
    from dotenv import load_dotenv, find_dotenv  # type: ignore
    # Load .env from the nearest location or fall back to project root
    dotenv_path = find_dotenv() or os.path.join(os.path.dirname(__file__), "..", ".env")
    load_dotenv(dotenv_path)
except Exception:
    # dotenv is optional; environment variables may already be set
    pass


@dataclass
class AppConfig:
    ocr_api_key: str
    ocr_endpoint: str = "https://vision.googleapis.com/v1/images:annotate"
    request_timeout_seconds: int = 60
    max_retries: int = 3
    retry_backoff_seconds: float = 1.5


def get_config() -> AppConfig:
    api_key: Optional[str] = os.environ.get("GOOGLE_VISION_API_KEY")
    if not api_key:
        raise RuntimeError(
            "Missing GOOGLE_VISION_API_KEY. Set it in environment or .env file."
        )
    return AppConfig(ocr_api_key=api_key)




