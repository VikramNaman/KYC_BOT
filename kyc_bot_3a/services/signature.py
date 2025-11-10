from typing import Optional, Tuple


def compute_signature_similarity(
    pan_image_path: str,
    kpi_image_path: str,
    pan_sig_aoi: Tuple[int, int, int, int] = (100, 480, 250, 100),
    kpi_sig_aoi: Tuple[int, int, int, int] = (650, 430, 300, 100),
) -> Tuple[Optional[float], str]:
    """Compute signature similarity between two images using Facenet embeddings and SSIM.

    Returns (score, status). If dependencies are missing or images cannot be read,
    returns (None, reason).
    """
    try:
        import cv2  # type: ignore
        import numpy as np  # noqa: F401
        from skimage.metrics import structural_similarity as ssim  # type: ignore
        from facenet_pytorch import InceptionResnetV1  # type: ignore
        import torch  # type: ignore
        import torch.nn.functional as F  # type: ignore
    except Exception as e:  # noqa: BLE001
        return None, f"Signature comparison unavailable: {e}"

    device = "cuda" if torch.cuda.is_available() else "cpu"
    try:
        model = InceptionResnetV1(pretrained="vggface2").eval().to(device)
    except Exception as e:  # noqa: BLE001
        return None, f"Model init failed: {e}"

    def preprocess_signature(image):
        if image is None:
            return None
        if len(image.shape) == 3:
            img = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
        else:
            img = image
        blur = cv2.GaussianBlur(img, (5, 5), 0)
        thresh = cv2.adaptiveThreshold(
            blur,
            255,
            cv2.ADAPTIVE_THRESH_MEAN_C,
            cv2.THRESH_BINARY_INV,
            25,
            15,
        )
        contours, _ = cv2.findContours(thresh, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        if not contours:
            return None
        x, y, w, h = cv2.boundingRect(max(contours, key=cv2.contourArea))
        signature = img[y : y + h, x : x + w]
        signature = cv2.resize(signature, (160, 160))
        signature = cv2.cvtColor(signature, cv2.COLOR_GRAY2RGB)
        return signature

    def get_embedding(image):
        tensor = torch.tensor(image.transpose(2, 0, 1)).unsqueeze(0).float() / 255.0
        tensor = tensor.to(device)
        with torch.no_grad():
            emb = model(tensor)
        return emb.cpu().numpy().flatten()

    def crop_signature_aoi(image_path: str, x: int, y: int, w: int, h: int):
        img = cv2.imread(image_path)
        if img is None:
            return None
        return img[y : y + h, x : x + w]

    pan_crop = crop_signature_aoi(pan_image_path, *pan_sig_aoi)
    kpi_crop = crop_signature_aoi(kpi_image_path, *kpi_sig_aoi)
    if pan_crop is None or kpi_crop is None:
        return None, "Error: Could not read or crop one or both images."

    sig1 = preprocess_signature(pan_crop)
    sig2 = preprocess_signature(kpi_crop)
    if sig1 is None or sig2 is None:
        return None, "No signature detected in one or both images"

    emb1, emb2 = get_embedding(sig1), get_embedding(sig2)
    sim = F.cosine_similarity(
        torch.tensor(emb1), torch.tensor(emb2), dim=0
    ).item()
    sig1_gray = cv2.cvtColor(sig1, cv2.COLOR_RGB2GRAY)
    sig2_gray = cv2.cvtColor(sig2, cv2.COLOR_RGB2GRAY)
    ssim_score = ssim(sig1_gray, sig2_gray)

    if sim > 0.75:
        status = "Strong Match (Cos-Sim > 0.75)"
    elif sim > 0.65 or ssim_score > 0.6:
        status = "Probable Match (Cos-Sim > 0.65 or SSIM > 0.6)"
    else:
        status = "Mismatch / Low Confidence"

    return round(sim, 3), status


def compute_signature_similarity_from_bytes(
    pan_bytes: bytes,
    kpi_bytes: bytes,
    pan_sig_aoi: Tuple[int, int, int, int] = (100, 480, 250, 100),
    kpi_sig_aoi: Tuple[int, int, int, int] = (650, 430, 300, 100),
) -> Tuple[Optional[float], str]:
    """Compute signature similarity using in-memory image bytes and provided AOIs.

    Mirrors the file-path variant but decodes via cv2.imdecode.
    """
    try:
        import cv2  # type: ignore
        import numpy as np  # type: ignore
        from skimage.metrics import structural_similarity as ssim  # type: ignore
        from facenet_pytorch import InceptionResnetV1  # type: ignore
        import torch  # type: ignore
        import torch.nn.functional as F  # type: ignore
    except Exception as e:  # noqa: BLE001
        return None, f"Signature comparison unavailable: {e}"

    device = "cuda" if torch.cuda.is_available() else "cpu"
    try:
        model = InceptionResnetV1(pretrained="vggface2").eval().to(device)
    except Exception as e:  # noqa: BLE001
        return None, f"Model init failed: {e}"

    def preprocess_signature(image):
        if image is None:
            return None
        if len(image.shape) == 3:
            img = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
        else:
            img = image
        blur = cv2.GaussianBlur(img, (5, 5), 0)
        thresh = cv2.adaptiveThreshold(
            blur,
            255,
            cv2.ADAPTIVE_THRESH_MEAN_C,
            cv2.THRESH_BINARY_INV,
            25,
            15,
        )
        contours, _ = cv2.findContours(thresh, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        if not contours:
            return None
        x, y, w, h = cv2.boundingRect(max(contours, key=cv2.contourArea))
        signature = img[y : y + h, x : x + w]
        signature = cv2.resize(signature, (160, 160))
        signature = cv2.cvtColor(signature, cv2.COLOR_GRAY2RGB)
        return signature

    def get_embedding(image):
        tensor = torch.tensor(image.transpose(2, 0, 1)).unsqueeze(0).float() / 255.0
        tensor = tensor.to(device)
        with torch.no_grad():
            emb = model(tensor)
        return emb.cpu().numpy().flatten()

    def crop_from_bytes(image_bytes: bytes, x: int, y: int, w: int, h: int):
        nparr = np.frombuffer(image_bytes, dtype=np.uint8)
        img = cv2.imdecode(nparr, cv2.IMREAD_COLOR)
        if img is None:
            return None
        return img[y : y + h, x : x + w]

    pan_crop = crop_from_bytes(pan_bytes, *pan_sig_aoi)
    kpi_crop = crop_from_bytes(kpi_bytes, *kpi_sig_aoi)
    if pan_crop is None or kpi_crop is None:
        return None, "Error: Could not read or crop one or both images. Check AOI coordinates."

    sig1 = preprocess_signature(pan_crop)
    sig2 = preprocess_signature(kpi_crop)
    if sig1 is None or sig2 is None:
        return None, "No signature detected in one or both images"

    emb1, emb2 = get_embedding(sig1), get_embedding(sig2)
    sim = F.cosine_similarity(
        torch.tensor(emb1).unsqueeze(0), torch.tensor(emb2).unsqueeze(0), dim=1
    ).item()
    sig1_gray = cv2.cvtColor(sig1, cv2.COLOR_RGB2GRAY)
    sig2_gray = cv2.cvtColor(sig2, cv2.COLOR_RGB2GRAY)
    ssim_score = ssim(sig1_gray, sig2_gray)

    if sim > 0.75:
        status = "Strong Match (Cos-Sim > 0.75)"
    elif sim > 0.65 or ssim_score > 0.6:
        status = "Probable Match (Cos-Sim > 0.65 or SSIM > 0.6)"
    else:
        status = "Mismatch / Low Confidence"

    return round(sim, 3), status


