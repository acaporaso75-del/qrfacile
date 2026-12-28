import io
import os
from contextlib import ExitStack
from uuid import uuid4
from PIL import Image, ImageOps

from qrfacile_app.services.storage import get_uploads_dir

MAX_ORIGINAL_MB = 20
MAX_ORIGINAL_BYTES = MAX_ORIGINAL_MB * 1024 * 1024

# Dimensioni
OPT_MAX_W = 1600
THUMB_W = 420

class LabelImageInputError(ValueError):
    """Messaggio di validazione che la pagina può mostrare alla cantina."""


def _safe_mkdir(path: str):
    os.makedirs(path, exist_ok=True)

def _to_rgb(img: Image.Image) -> Image.Image:
    # Forza orientamento EXIF e converte a RGB per JPG
    img = ImageOps.exif_transpose(img)
    if "A" in img.getbands() or "transparency" in img.info:
        if img.mode != "RGBA":
            img = img.convert("RGBA")
        background = Image.new("RGB", img.size, "white")
        background.paste(img, mask=img)
        return background
    return img if img.mode == "RGB" else img.convert("RGB")

def _resize_to_width(img: Image.Image, width: int) -> Image.Image:
    if img.width <= width:
        return img
    ratio = width / float(img.width)
    h = max(1, int(img.height * ratio))
    return img.resize((width, h), Image.LANCZOS)

def process_label_image(upload_file, winery_id: int, label_id: int) -> dict:
    """
    Salva:
      - original.jpg (RGB)
      - optimized.jpg (ridimensionata)
      - thumb.webp (piccola, veloce)
    Ritorna path relativi a /uploads.
    """
    size = getattr(upload_file, "size", None)
    if size is not None and size > MAX_ORIGINAL_BYTES:
        raise LabelImageInputError(f"File troppo grande (max {MAX_ORIGINAL_MB}MB)")
    data = upload_file.file.read(MAX_ORIGINAL_BYTES + 1)
    if not data:
        raise LabelImageInputError("File vuoto")
    if len(data) > MAX_ORIGINAL_BYTES:
        raise LabelImageInputError(f"File troppo grande (max {MAX_ORIGINAL_MB}MB)")

    try:
        img = Image.open(io.BytesIO(data), formats=("JPEG", "PNG", "WEBP"))
        if img.width * img.height > 40000000:
            raise ValueError("Immagine troppo grande")
    except Exception as exc:
        raise LabelImageInputError("Formato immagine non valido (usa JPG/PNG/WebP)") from exc

    # Pillow può leggere l'intestazione anche quando i pixel sono incompleti.
    with img:
        try:
            img_rgb = _to_rgb(img)
            img_rgb.info.clear()
        except (OSError, ValueError, SyntaxError) as exc:
            raise LabelImageInputError(
                "Immagine incompleta o danneggiata. Riprova con il file originale."
            ) from exc

    uploads_dir = get_uploads_dir()
    base_rel = f"labels/{int(winery_id)}/{int(label_id)}"
    base_abs = uploads_dir / base_rel
    _safe_mkdir(base_abs)

    # Keep the published generation readable while all three new files are written.
    version = uuid4().hex
    original_rel = f"{base_rel}/{version}-original.jpg"
    optimized_rel = f"{base_rel}/{version}-optimized.jpg"
    thumb_rel = f"{base_rel}/{version}-thumb.webp"
    with ExitStack() as cleanup:
        for relative, image, fmt, options in (
            (original_rel, img_rgb, "JPEG", {"quality": 92, "optimize": True, "progressive": True}),
            (optimized_rel, _resize_to_width(img_rgb, OPT_MAX_W), "JPEG", {"quality": 88, "optimize": True, "progressive": True}),
            (thumb_rel, _resize_to_width(img_rgb, THUMB_W), "WEBP", {"quality": 82, "method": 6}),
        ):
            path = uploads_dir / relative
            with path.open("xb") as handle:
                cleanup.callback(path.unlink, missing_ok=True)
                image.save(handle, format=fmt, **options)
                handle.flush()
                os.fsync(handle.fileno())
        cleanup.pop_all()

    return {
        "label_img_original": original_rel,
        "label_img_optimized": optimized_rel,
        "label_img_thumb": thumb_rel,
    }

