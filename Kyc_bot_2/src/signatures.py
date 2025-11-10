from __future__ import annotations

import os
from dataclasses import dataclass
from typing import List, Optional, Tuple

# Optional heavy dependencies. The module is resilient if they are missing.
try:
    import cv2  # type: ignore
    import numpy as np  # type: ignore
    from skimage.metrics import structural_similarity as ssim  # type: ignore
    import torch  # type: ignore
    import torch.nn.functional as F  # type: ignore
    try:
        from facenet_pytorch import InceptionResnetV1  # type: ignore
    except Exception:  # pragma: no cover - dependency optional
        InceptionResnetV1 = None  # type: ignore
except Exception:  # pragma: no cover - dependency optional
    cv2 = None  # type: ignore
    np = None  # type: ignore
    ssim = None  # type: ignore
    InceptionResnetV1 = None  # type: ignore
    torch = None  # type: ignore
    F = None  # type: ignore


_MODEL = None
_DEVICE = None


def _deps_available() -> bool:
    return all([cv2 is not None, np is not None, ssim is not None, torch is not None, InceptionResnetV1 is not None])


def _ensure_model() -> None:
    global _MODEL, _DEVICE
    if _MODEL is not None:
        return
    if not _deps_available():
        return
    # Ensure model cache is writable in current workspace
    try:
        local_cache = os.path.join(os.getcwd(), ".cache")
        os.makedirs(local_cache, exist_ok=True)
        os.environ.setdefault("XDG_CACHE_HOME", local_cache)
        os.environ.setdefault("TORCH_HOME", os.path.join(local_cache, "torch"))
    except Exception:
        pass
    _DEVICE = "cuda" if torch and torch.cuda.is_available() else "cpu"  # type: ignore[attr-defined]
    # Pretrained model used as a generic feature extractor (as per reference code)
    _MODEL = InceptionResnetV1(pretrained="vggface2").eval().to(_DEVICE)  # type: ignore[misc]


def _preprocess_signature(image_path: str) -> Optional["np.ndarray"]:
    if not _deps_available():
        return None
    img = cv2.imread(image_path, cv2.IMREAD_GRAYSCALE)  # type: ignore[attr-defined]
    if img is None:
        return None
    blur = cv2.GaussianBlur(img, (5, 5), 0)  # type: ignore[attr-defined]
    thresh = cv2.adaptiveThreshold(
        blur,
        255,
        cv2.ADAPTIVE_THRESH_MEAN_C,  # type: ignore[attr-defined]
        cv2.THRESH_BINARY_INV,  # type: ignore[attr-defined]
        25,
        15,
    )
    contours, _ = cv2.findContours(thresh, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)  # type: ignore[attr-defined]
    if not contours:
        return None
    x, y, w, h = cv2.boundingRect(max(contours, key=cv2.contourArea))  # type: ignore[attr-defined]
    signature = img[y : y + h, x : x + w]
    try:
        signature = cv2.resize(signature, (160, 160))  # type: ignore[attr-defined]
        signature = cv2.cvtColor(signature, cv2.COLOR_GRAY2RGB)  # type: ignore[attr-defined]
    except Exception:
        return None
    return signature


def _get_embedding(image_rgb: "np.ndarray") -> Optional["np.ndarray"]:
    if not _deps_available():
        return None
    _ensure_model()
    if _MODEL is None:
        return None
    tensor = torch.tensor(image_rgb.transpose(2, 0, 1)).unsqueeze(0).float() / 255.0  # type: ignore[attr-defined]
    tensor = tensor.to(_DEVICE)
    with torch.no_grad():  # type: ignore[attr-defined]
        emb = _MODEL(tensor)
    return emb.detach().cpu().numpy().flatten()


@dataclass
class SignatureComparison:
    comparison: str
    similarity_score: float
    status: str
    error: Optional[str] = None


def signature_similarity(img1_path: str, img2_path: str) -> SignatureComparison:
    if not _deps_available():
        return SignatureComparison(
            comparison=f"{os.path.basename(img1_path)} vs {os.path.basename(img2_path)}",
            similarity_score=0.0,
            status="Skipped",
            error=(
                "Missing dependencies: opencv-python-headless, scikit-image, torch, torchvision, facenet-pytorch"
            ),
        )

    sig1 = _preprocess_signature(img1_path)
    sig2 = _preprocess_signature(img2_path)
    if sig1 is None or sig2 is None:
        return SignatureComparison(
            comparison=f"{os.path.basename(img1_path)} vs {os.path.basename(img2_path)}",
            similarity_score=0.0,
            status="No signature detected",
        )

    emb1 = _get_embedding(sig1)
    emb2 = _get_embedding(sig2)
    if emb1 is None or emb2 is None:
        return SignatureComparison(
            comparison=f"{os.path.basename(img1_path)} vs {os.path.basename(img2_path)}",
            similarity_score=0.0,
            status="Skipped",
            error="Model not available",
        )

    sim = float(
        F.cosine_similarity(  # type: ignore[attr-defined]
            torch.tensor(emb1), torch.tensor(emb2), dim=0
        ).item()
    )

    sig1_gray = cv2.cvtColor(sig1, cv2.COLOR_RGB2GRAY)  # type: ignore[attr-defined]
    sig2_gray = cv2.cvtColor(sig2, cv2.COLOR_RGB2GRAY)  # type: ignore[attr-defined]
    try:
        ssim_score = float(ssim(sig1_gray, sig2_gray))  # type: ignore[misc]
    except Exception:
        ssim_score = 0.0

    if sim > 0.75:
        status = "Strong Match"
    elif ssim_score > 0.6:
        status = "Probable Match"
    else:
        status = "Mismatch / Low Confidence"

    return SignatureComparison(
        comparison=f"{os.path.basename(img1_path)} vs {os.path.basename(img2_path)}",
        similarity_score=round(sim, 3),
        status=status,
    )


def _find_if_exists(cwd: str, names: List[str]) -> Optional[str]:
    for n in names:
        p = os.path.join(cwd, n)
        if os.path.exists(p):
            return p
    return None


def run_default_comparisons(cwd: Optional[str] = None) -> List[SignatureComparison]:
    base = cwd or os.getcwd()

    # Define default pairs inspired by the reference code
    pan_devegowda = _find_if_exists(base, ["PAN_Devegowda.jpeg", "PAN_Devegowda.jpg"])  # type: ignore[list-item]
    pan_mahendra = _find_if_exists(base, ["PAN_MahendraS.jpeg", "PAN_MahendraS.jpg"])  # type: ignore[list-item]
    form2 = _find_if_exists(base, ["Form2_Declaration_SiriComforts.jpeg", "Form2_Declaration_SiriComforts.jpg"])  # type: ignore[list-item]
    agreement = _find_if_exists(base, [
        "Estamp Agreement.png",
        "Estamp Agreement.jpeg",
        "DocumentSheet_Agreement_Continuation.jpeg",
        "DocumentSheet_Agreement_Continuation.jpg",
        "EShamp Agreement.png",  # minor typo variants
    ])

    pairs: List[Tuple[str, str, str]] = []
    if pan_devegowda and form2:
        pairs.append(("Licensee (Devegowda) PAN vs Form2", pan_devegowda, form2))
    if pan_mahendra and agreement:
        pairs.append(("Owner (Mahendra) PAN vs Agreement", pan_mahendra, agreement))
    if pan_devegowda and agreement:
        pairs.append(("Licensee PAN vs Agreement", pan_devegowda, agreement))

    results: List[SignatureComparison] = []
    for label, a, b in pairs:
        comp = signature_similarity(a, b)
        comp.comparison = label
        results.append(comp)

    return results


