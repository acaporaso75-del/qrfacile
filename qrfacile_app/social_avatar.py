"""One portrait for four networks. Only deliver files decoded to the published URL."""

from functools import lru_cache
from io import BytesIO
from typing import NamedTuple

import zxingcpp
from PIL import Image, ImageDraw, ImageOps

from .business_card_social import _media, _qr, _slots

SIZES = (400, 320, 284)


class Portrait(NamedTuple):
    png: bytes
    width: int
    message: str


def matches(image, url):
    codes = zxingcpp.read_barcodes(image, formats=zxingcpp.BarcodeFormat.QRCode)
    return len(codes) == 1 and codes[0].text == url


def verified(raw, url):
    with Image.open(BytesIO(raw)) as original:
        if not matches(original, url):
            return False
        for size in SIZES:
            sample = original.resize((size, size), Image.Resampling.LANCZOS)
            mask = Image.new("L", sample.size)
            ImageDraw.Draw(mask).ellipse((0, 0, size - 1, size - 1), fill=255)
            sample.paste("white", (0, 0, size, size), ImageOps.invert(mask))
            compressed = BytesIO()
            sample.save(compressed, "JPEG", quality=70)
            with Image.open(compressed) as jpeg:
                if not matches(sample, url) or not matches(jpeg, url):
                    return False
    return True


def render(photo, url, side, scale, contrast):
    modules = list(_qr(url).matrix_iter(border=4))
    width = len(modules) * scale
    if width > 320:
        return None
    # Keep even the outer corners inside the circular crop.
    x = max(245, 120 + width // 2) - width // 2
    if side == "right":
        x = 1080 - x - width
    y = min(735, 850 - width // 2) - width // 2
    img = photo.copy()
    stamp = Image.new("L", (len(modules),) * 2)
    stamp.putdata([0 if dot else 255 for row in modules for dot in row])
    stamp = stamp.resize((width, width), Image.Resampling.NEAREST)
    tile = img.crop((x, y, x + width, y + width))
    light = Image.blend(tile, Image.new("RGB", tile.size, (207, 216, 213)), contrast)
    dark = Image.blend(tile, Image.new("RGB", tile.size, (9, 24, 28)), contrast)
    img.paste(Image.composite(light, dark, stamp), (x, y))
    buf = BytesIO()
    img.save(buf, "PNG")
    return buf.getvalue(), width


@lru_cache(maxsize=12)
def build(photo, url, side="left"):
    if not photo:
        return Portrait(
            b"",
            0,
            "Aggiungi una foto al biglietto e pubblicalo per creare il profilo con QR.",
        )
    with _slots:
        source = _media({"photo": photo}, "photo")
        if source is None:
            return Portrait(
                b"", 0, "Foto non leggibile. Sostituiscila e ripubblica il biglietto."
            )
        square = ImageOps.fit(source, (1080, 1080), method=Image.Resampling.LANCZOS)
        base = Image.new("RGB", square.size, "white")
        base.paste(square, mask=square.getchannel("A"))
        count = _qr(url).symbol_size(border=4)[0]
        for target, opacity in ((205, 0.76), (250, 0.9), (300, 1)):
            result = render(base, url, side, max(1, round(target / count)), opacity)
            if result and verified(result[0], url):
                return Portrait(
                    *result,
                    "QR verificato sul PNG e nei ritagli circolari a 400, 320 e 284 px, anche in JPEG.",
                )
        return Portrait(
            b"",
            0,
            "Scansione non affidabile. Prova l’altro lato o cambia foto. Puoi usare il formato Profilo standard.",
        )
