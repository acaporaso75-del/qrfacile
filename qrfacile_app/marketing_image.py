import base64
from io import BytesIO
from PIL import Image, ImageOps

MAX_IMAGE = 1_000_000


def image_data(raw):
    if not raw or len(raw) > MAX_IMAGE:
        raise ValueError("Ogni immagine può avere al massimo 1 MB")
    try:
        with Image.open(BytesIO(raw), formats=("PNG", "JPEG", "WEBP")) as img:
            if img.width * img.height > 8_000_000 or getattr(img, "is_animated", False):
                raise ValueError()
            img = ImageOps.exif_transpose(img).convert("RGBA")
            img.thumbnail((780, 520))
            # Rebuild pixels to discard original metadata.
            pixels = Image.new("RGBA", img.size)
            pixels.paste(img)
            buffer = BytesIO()
            pixels.save(buffer, "WEBP", quality=91)
    except (OSError, ValueError, Image.DecompressionBombError):
        raise ValueError("Usa un file PNG, JPEG o WebP statico con dimensioni valide") from None
    return base64.b64encode(buffer.getvalue()).decode("ascii")
