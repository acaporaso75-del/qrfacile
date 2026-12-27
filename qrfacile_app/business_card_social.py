"""Social exports. A publication is the sole source of identity and QR content."""

import base64
import hashlib
import io
import json
import logging
import re
import zipfile
from functools import lru_cache
from html import escape
from pathlib import Path
from threading import BoundedSemaphore
from urllib.parse import urlsplit

import reportlab
import segno
from PIL import Image, ImageDraw, ImageFont, ImageOps

FORMATS = {
    "profilo": ("Profilo", 1080, 1080),
    "post": ("Post quadrato", 1080, 1080),
    "verticale": ("Post verticale", 1080, 1350),
    "storia": ("Storia e stato WhatsApp", 1080, 1920),
    "link": ("Anteprima link", 1200, 630),
    "firma": ("Firma email", 960, 270),
}
THEMES = {"classico": "Avorio", "studio": "Studio", "linea": "Linea"}
FONTS = Path(reportlab.__file__).parent / "fonts"
_slots = BoundedSemaphore(2)


def identity(data):
    return " ".join(
        (data.get(k) or "").strip() for k in ("first_name", "last_name")
    ).strip()


def caption(data, url):
    info = " · ".join(data[k] for k in ("job_title", "company") if data.get(k))
    return "\n".join(filter(None, [identity(data), info, "Salva il mio contatto", url]))


def version(data, url):
    # Only public values affect the cache. Draft changes do not churn preview URLs.
    return hashlib.sha256(
        json.dumps([url, data], ensure_ascii=False, sort_keys=True).encode()
    ).hexdigest()[:24]


def theme(data):
    t = data.get("template")
    return t if t in THEMES else "classico"


def og(data, url):
    image = url + "/social/" + version(data, url) + ".png"
    title = identity(data)
    description = " · ".join(
        filter(
            None,
            [
                data.get("job_title"),
                data.get("company"),
                "Salva il contatto in rubrica",
            ],
        )
    )
    fields = {
        "type": "profile",
        "title": title,
        "description": description,
        "url": url,
        "image": image,
        "image:type": "image/png",
        "image:width": "1200",
        "image:height": "630",
        "image:alt": "Biglietto digitale di " + title,
    }
    return "".join(
        f'<meta property="og:{k}" content="{escape(v)}">' for k, v in fields.items()
    )


def _media(data, key):
    if not data.get(key):
        return None
    try:
        raw = base64.b64decode(data[key], validate=True)
        with Image.open(io.BytesIO(raw), formats=("WEBP",)) as img:
            if img.width <= 780 and img.height <= 520:
                return img.convert("RGBA")
    except (ValueError, OSError, Image.DecompressionBombError):
        return None


def _font(size, bold=False):
    return ImageFont.truetype(str(FONTS / ("VeraBd.ttf" if bold else "Vera.ttf")), size)


@lru_cache(maxsize=64)
def _qr(url):
    return segno.make(url, error="m", micro=False)


def _paint(data, url, style, kind):
    _, w, h = FORMATS[kind]
    accent = data.get("accent") or "#15675B"
    if not re.fullmatch("#[0-9A-Fa-f]{6}", accent):
        accent = "#15675B"
    rgb = bytes.fromhex(accent[1:])
    ink = tuple(int(c * 0.32) + 12 for c in rgb)
    mist = tuple(214 + int(c * 0.14) for c in rgb)
    dark = style == "studio"
    paper = (248, 246, 240)
    bg, fg = (ink, paper) if dark else (mist if style == "linea" else paper, ink)
    pop = (233, 184, 114) if dark else accent
    img = Image.new("RGB", (w, h), bg)
    draw = ImageDraw.Draw(img)
    name = identity(data)
    logo = _media(data, "logo")
    portrait = _media(data, "photo")
    host = urlsplit(url).hostname
    initial = "".join(data.get(k, "")[:1] for k in ("first_name", "last_name")).upper()

    def line(text, x, y, width, size, bold=False, center=False, color=None):
        value = " ".join((text or "").split())
        if not value:
            return
        font = _font(size, bold)
        length = draw.textlength(value, font=font)
        if length > width:
            font = _font(max(min(size, 23), int(size * width / length)), bold)
        if draw.textlength(value, font=font) > width:
            while value and draw.textlength(value + "…", font=font) > width:
                value = value[:-1]
            value += "…"
        draw.text(
            (x, y), value, font=font, fill=color or fg, anchor="mm" if center else "lm"
        )

    def picture(x, y, s, circle=False):
        mask = Image.new("L", (s, s))
        m = ImageDraw.Draw(mask)
        m.rounded_rectangle(
            (0, 0, s - 1, s - 1),
            radius=s // 2 if circle or style == "classico" else 38,
            fill=255,
        )
        flat = Image.new("RGB", (s, s), mist if dark else ink)
        if portrait:
            pic = ImageOps.fit(portrait, (s, s), method=Image.Resampling.LANCZOS)
            flat.paste(pic, mask=pic.getchannel("A"))
        img.paste(flat, (x, y), mask)
        if not portrait:
            line(initial, x + s // 2, y + s // 2, s - 24, s // 3, True, True, bg)

    def mark(x, y, width, height):
        if logo:
            tile = ImageOps.contain(
                logo, (width - 32, height - 24), method=Image.Resampling.LANCZOS
            )
            draw.rounded_rectangle(
                (x, y, x + width, y + height), radius=15, fill="white"
            )
            img.paste(
                tile,
                (x + (width - tile.width) // 2, y + (height - tile.height) // 2),
                tile,
            )
        else:
            line(data.get("company") or initial, x, y + height // 2, width, 34, True)

    def code(cx, cy, side):
        qr = _qr(url)
        n = qr.symbol_size(border=4)[0]
        scale = side // n
        dim = n * scale
        px = cx - dim // 2
        py = cy - dim // 2
        draw.rounded_rectangle(
            (
                cx - side // 2 - 6,
                cy - side // 2 - 6,
                cx + side // 2 + 6,
                cy + side // 2 + 6,
            ),
            radius=24,
            fill="white",
        )
        for j, row in enumerate(qr.matrix_iter(scale=1, border=4)):
            for i, on in enumerate(row):
                if on:
                    x = px + i * scale
                    y = py + j * scale
                    draw.rectangle((x, y, x + scale - 1, y + scale - 1), fill="black")

    def divider(y, a, b):
        draw.line((a, y, b, y), fill=pop, width=3)
        draw.ellipse((a - 1, y - 6, a + 11, y + 6), fill=pop)

    def person(x, y, width, sz):
        line(data.get("first_name"), x, y, width, sz)
        line(data.get("last_name"), x, y + sz + 6, width, sz, True)
        line(data.get("job_title"), x, y + sz + 69, width, 34)

    if kind == "profilo":
        draw.ellipse((21, 21, 1059, 1059), outline=pop, width=6)
        draw.ellipse((40, 40, 1040, 1040), outline=pop, width=2)
        picture(383, 38, 314, True)
        code(540, 650, 580)
    elif kind == "firma":
        picture(19, 31, 208, True)
        line(name, 255, 72, 448, 39, True)
        line(data.get("job_title"), 255, 122, 436, 26)
        line(data.get("company"), 255, 162, 436, 24, True)
        line("Salva il contatto", 255, 213, 420, 23)
        code(825, 135, 238)
    elif kind == "link":
        picture(48, 85, 338, True)
        mark(97, 451, 240, 94)
        person(417, 196, 455, 65)
        line(data.get("company"), 417, 114, 435, 25, True)
        divider(410, 417, 820)
        line("Salva il mio contatto", 417, 475, 436, 31, True)
        line(host, 417, 526, 414, 23)
        code(1020, 305, 314)
    elif kind == "storia":
        draw.arc((92, 156, 988, 1052), 185, 355, fill=pop, width=4)
        picture(281, 208, 518, True)
        mark(408, 758, 264, 98)
        line(name, 540, 954, 938, 78, True, True)
        line(data.get("job_title"), 540, 1045, 920, 41, False, True)
        line(data.get("company"), 540, 1111, 910, 31, True, True)
        code(540, 1390, 449)
        line("Salva il mio contatto", 540, 1682, 900, 42, True, True)
        line(host, 540, 1747, 900, 30, False, True)
    else:
        stretch = h - 1080
        r = 438 + stretch // 3
        draw.arc((w - r - 124, -42, w + 34, r + 116), 155, 348, fill=pop, width=5)
        picture(w - r - 58, 66, r)
        mark(66, 72, 272, 112)
        line(data.get("company"), 66, 245, 420, 30, True)
        line("BIGLIETTO DIGITALE", 66, 358 + stretch // 3, 425, 24)
        divider(401 + stretch // 3, 66, 417)
        person(64, 558 + stretch // 2, 530, 86)
        code(825, 775 + stretch, 386)
        line("Salva il mio contatto", 66, 917 + stretch, 520, 37, True)
        line(host, 66, 978 + stretch, 508, 27)
    buf = io.BytesIO()
    img.save(buf, format="PNG", compress_level=5)
    return buf.getvalue()


@lru_cache(maxsize=42)
def _cached(payload, url, style, kind):
    with _slots:
        return _paint(json.loads(payload), url, style, kind)


def asset(data, url, style, kind):
    # Do not retain email addresses, contact numbers or unrelated fields in the image cache.
    fields = (
        "first_name",
        "last_name",
        "company",
        "job_title",
        "logo",
        "photo",
        "accent",
    )
    payload = json.dumps({k: data.get(k) or "" for k in fields}, ensure_ascii=False)
    return _cached(payload, url, style, kind)


def portrait(data, url, side="left"):
    from .social_avatar import build

    return build(data.get("photo") or "", url, side)


def warm(data, url):
    try:
        for kind in FORMATS:
            asset(data, url, theme(data), kind)
        portrait(data, url)
    except Exception:
        logging.getLogger(__name__).exception("Social preview unavailable")


def signature(data, url, style):
    src = base64.b64encode(asset(data, url, style, "firma")).decode("ascii")
    return f'<!doctype html><meta charset="utf-8"><a href="{escape(url)}"><img src="data:image/png;base64,{src}" width="480" alt="{escape(identity(data))}" style="width:100%;max-width:480px;height:auto"></a><br><a href="{escape(url)}">Salva il contatto · {escape(url)}</a>'


def archive(data, url, style, side="left"):
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:

        def entry(name, body):
            info = zipfile.ZipInfo(name)
            info.create_system = 3
            info.external_attr = 0o600 << 16
            z.writestr(info, body)

        for k in FORMATS:
            entry(k + ".png", asset(data, url, style, k))
        avatar = portrait(data, url, side)
        if avatar.png:
            entry("profilo-discreto.png", avatar.png)
            entry(
                "verifica-profilo.txt",
                avatar.message
                + "\nSimulazione locale. Verifica anche la foto dopo il caricamento.\n"
                + url,
            )
        entry("firma.html", signature(data, url, style))
        entry("testo.txt", caption(data, url))
        entry("link.txt", url)
    return out.getvalue()
