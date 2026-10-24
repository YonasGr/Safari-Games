import logging
from pathlib import Path
from typing import Optional
from src.core.config import settings

logger = logging.getLogger(__name__)

UPLOADS_DIR = Path("uploads/deposits")
UPLOADS_DIR.mkdir(parents=True, exist_ok=True)

def save_screenshot(filename: str, content: bytes) -> None:
    """Save a payment screenshot to the EC2 host's persistent upload volume."""
    with open(UPLOADS_DIR / filename, "wb") as f:
        f.write(content)
    logger.info("Saved screenshot %s to local upload storage", filename)


def get_screenshot(filename: str) -> tuple[Optional[bytes], Optional[str]]:
    """Retrieve screenshot bytes and its MIME type from local upload storage."""
    ext = filename.split(".")[-1].lower()
    mime_types = {"jpg": "image/jpeg", "jpeg": "image/jpeg", "png": "image/png", "webp": "image/webp"}
    mime = mime_types.get(ext, "image/jpeg")

    path = UPLOADS_DIR / filename
    if path.is_file():
        try:
            with open(path, "rb") as f:
                content = f.read()
            logger.info("Successfully retrieved screenshot %s from local upload storage", filename)
            return content, mime
        except Exception:
            logger.exception("Failed to read screenshot %s from local disk", filename)

    return None, None
