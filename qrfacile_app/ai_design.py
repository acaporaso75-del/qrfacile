"""Local semantic art direction. No inference requests leave the staging server."""

import os
from functools import lru_cache
from pathlib import Path
from threading import Lock

MODEL = "Xenova/paraphrase-multilingual-MiniLM-L12-v2@2c4055b12046f11709e9df2c122e59ffbdc2f900:int8/design1"
STYLES = {
    "Atelier": (
        "Eleganza sartoriale, lusso, boutique di moda, eleganza classica, alta gamma, raffinato, oro e velluto.",
        "#803650",
        "#ffe1d1",
    ),
    "Officina": (
        "Meccanica, ricambi e logistica industriale, magazzino, precisione tecnica, essenziale e funzionale.",
        "#144655",
        "#ffc459",
    ),
    "Riviera": (
        "Gelateria artigianale, menù, cucina, colori freschi e leggeri, vacanze, mare, sole e dolci.",
        "#006559",
        "#b8eedb",
    ),
    "Forma": (
        "Design minimale e pulito, geometrie contemporanee, architetti, showroom di arredamento, studio professionale.",
        "#283f49",
        "#edca99",
    ),
    "Terra": (
        "Vigneti e vini, cantina, tradizione italiana, materie naturali, territorio rurale, calore e autenticità.",
        "#485433",
        "#ecd7a8",
    ),
    "Notturno": (
        "Spettacolo, concerto jazz, teatro, musica, festival, eventi serali, luci e colori forti, energia.",
        "#332568",
        "#ffb367",
    ),
    "Orbita": (
        "Spazio, scienza, musei e laboratori, scuola e quiz interattivi, tecnologia digitale, futuro e innovazione.",
        "#10376c",
        "#79eef0",
    ),
    "Galleria": (
        "Creatività artistica, portfolio di fotografia, mostre, galleria d'arte, illustrazione, rivista editoriale.",
        "#823a20",
        "#ffc89e",
    ),
}
LOCK = Lock()


@lru_cache(maxsize=1)
def _load():
    import numpy as np
    import onnxruntime as rt
    from tokenizers import Tokenizer

    base = Path(os.environ["QR_AI_MODEL"])
    tokenizer = Tokenizer.from_file(str(base / "tokenizer.json")).compile()
    opts = rt.SessionOptions()
    opts.intra_op_num_threads = 2
    opts.inter_op_num_threads = 1
    net = rt.InferenceSession(
        str(base / "model_quantized.onnx"),
        sess_options=opts,
        providers=["CPUExecutionProvider"],
    )

    def embed(sentence):
        ids = tokenizer.encode(sentence).ids
        x = np.array([ids[:127] + ids[-1:] if len(ids) > 128 else ids], dtype=np.int64)
        z = net.run(
            None,
            {
                "input_ids": x,
                "token_type_ids": np.zeros_like(x),
                "attention_mask": np.ones_like(x),
            },
        )[0][0].mean(axis=0)
        return z / max(np.linalg.norm(z), 1e-8)

    return embed, np.stack([embed(v[0]) for v in STYLES.values()])


def suggest(brief):
    with LOCK:
        embed, vectors = _load()
        scores = vectors @ embed(brief)
        return [list(STYLES)[i] for i in (-scores).argsort()[:3]]


# Module, fictional brand, brief, title, two editable pairs.
SAMPLES = {
    "wine": (
        "Wine",
        "Tenuta del Colle",
        "Vigneti del Sannio, tradizione italiana e territorio",
        "Falanghina del Sannio",
        "Lotto",
        "L26",
        "Allergeni",
        "Contiene solfiti",
    ),
    "link": (
        "Link",
        "Forma Casa",
        "Showroom di arredamento e design minimale",
        "Collezione Casa",
        "Catalogo",
        "2027",
        "In evidenza",
        "Poltrona Alba",
    ),
    "marketing": (
        "Marketing",
        "Via Rosa",
        "Boutique di moda, eleganza raffinata, borse in pelle",
        "Benvenuta in boutique",
        "Primo acquisto",
        "−15%",
        "Codice",
        "MODA15",
    ),
    "vcard": (
        "Biglietti",
        "Studio Ferri",
        "Studio professionale di architettura contemporanea",
        "Luca Ferri",
        "Ruolo",
        "Architetto",
        "Sede",
        "Milano",
    ),
    "menu": (
        "Menù",
        "Gelateria Riviera",
        "Gelateria artigianale, colori freschi, mare e sole",
        "Coppa due gusti",
        "Pistacchio e fragola",
        "4,50 €",
        "Allergeni",
        "Latte · Pistacchi",
    ),
    "events": (
        "Eventi",
        "Piazza Jazz",
        "Musica dal vivo, concerto jazz, festival serale",
        "Jazz sotto le stelle",
        "20:30",
        "Trio Aurora",
        "22:00",
        "Jam session",
    ),
    "quiz": (
        "Quiz",
        "Museo delle Scienze",
        "Quiz interattivi sullo spazio, scuola, tecnologia e scienza",
        "Qual è il pianeta rosso?",
        "A",
        "Marte",
        "B",
        "Venere",
    ),
    "warehouse": (
        "Magazzino",
        "Ciclo Lab",
        "Officina meccanica, ricambi, logistica industriale",
        "Dischi freno",
        "Scaffale",
        "B · 03",
        "Giacenza",
        "24 pz",
    ),
}
FIELDS = ("company", "brief", "title", "left1", "right1", "left2", "right2")


def sample(key):
    return dict(zip(FIELDS, SAMPLES[key][1:]), accent="", logo="", photo="")


def enabled():
    from .module_plans import production
    if production():
        return (os.getenv("QRFACILE_AI_RELEASE")=="1" and os.getenv("QRFACILE_AI_BINDINGS")=="1"
          and os.getenv("PAYPAL_MODE")=="live" and bool(os.getenv("QR_AI_MODEL")))
    return (
        os.getenv("APP_ENV") == "staging"
        and os.getenv("PAYPAL_MODE") == "sandbox"
        and os.getenv("QRFACILE_AI_STUDIO") == "1"
    )


def palette(style, custom):
    ink, light = STYLES[style][1:]
    if not custom:
        return ink, light
    rgb = bytes.fromhex(custom[1:])
    # Preserve original accent in the mark, mix a dark and a pale tone for readable text.
    return "#" + bytes(int(c * 0.32) for c in rgb).hex(), "#" + bytes(
        195 + int(c * 0.23) for c in rgb
    ).hex()


def resume_link(key):
    if not enabled() or key not in SAMPLES:
        return ""
    return (f'<p><a class="btn" href="/app/ai/{key}?resume=1" '
            'style="display:inline-block;padding:12px 16px;background:#10564e;color:white;border-radius:12px">'
            'Riprendi la grafica AI →</a></p>')


def design_link(key):
    if not enabled() or key not in SAMPLES:
        return ""
    return (
        f'<p><a href="/app/ai/{key}" style="display:inline-block;background:#124f48;color:white;'
        'padding:12px 16px;border-radius:12px;font-weight:650">'
        'QRFacile AI · Prova tre grafiche</a></p>'
    )
