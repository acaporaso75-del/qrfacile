"""Scelta del motore del browser per le prove: Chromium, Firefox o WebKit.

Si sceglie con la variabile PROVE_MOTORE; senza, resta Chromium. WebKit e' il motore su cui si basa Safari,
ma quello delle prove gira su Linux: non e' Safari vero e non dice nulla su iPhone, iPad e Mac veri.
Un motore sconosciuto o non installato fa fallire le prove: non le salta e non ripiega su Chromium.
"""
from __future__ import annotations

import os

MOTORI = ("chromium", "firefox", "webkit")
# I permessi che ogni motore di Playwright conosce fra quelli chiesti dalle prove; chiederne un altro e' un errore.
# In Firefox gli appunti si aprono con una preferenza all'avvio, non con un permesso.
PERMESSI = {"firefox": frozenset(), "webkit": frozenset({"clipboard-read"})}


def motore_scelto(ambiente=os.environ) -> str:
    motore = ambiente.get("PROVE_MOTORE", "chromium")
    if motore not in MOTORI:
        raise ValueError(f"PROVE_MOTORE={motore!r}: i motori sono {', '.join(MOTORI)}")
    return motore


def file_esiti(motore: str) -> str:
    """scripts/build_button_matrix.py raccoglie i soli results.json: gli altri motori ripetono prove gia' contate."""
    return "results.json" if motore == "chromium" else f"results-{motore}.json"


def avvia(playwright, motore: str, regole: str):
    if motore == "chromium":
        return playwright.chromium.launch(args=[f"--host-resolver-rules={regole}"])
    # Solo Chromium accetta regole DNS proprie. Per gli altri il workflow porta il sito finto a questo computer e
    # fa girare tutte le prove, browser compreso, nel gruppo di sistema senza uscita di rete.
    # Firefox ricorda i testi scritti nei moduli e li ripropone a tutte le prove seguenti, anche in un altro contesto. Se
    # il riquadro dei suggerimenti si apre fra la scrittura e il clic, il clic serve solo a chiuderlo e il modulo non
    # parte. Ogni prova deve cominciare senza i testi delle altre: quella memoria resta spenta.
    preferenze = {"firefox_user_prefs": {"dom.events.testing.asyncClipboard": True, "browser.formfill.enable": False}
                  } if motore == "firefox" else {}
    return getattr(playwright, motore).launch(**preferenze)


def controlla_motore(browser, motore: str) -> None:
    """Un'area con un browser suo (per esempio il finto PayPal) userebbe Chromium anche quando se ne chiede un altro."""
    usato = browser.browser_type.name
    assert usato == motore, f"chiesto {motore}, ma questa prova avvia {usato}"


def opzioni_vista(opzioni: dict, motore: str) -> dict:
    """Firefox non sa fingersi un telefono (is_mobile): restano la larghezza di 390 px e il tocco."""
    return {k: v for k, v in opzioni.items() if not (motore == "firefox" and k == "is_mobile")}


def adatta_permessi(contesto, motore: str) -> None:
    if motore not in PERMESSI:
        return
    concedi = contesto.grant_permissions

    def concedi_conosciuti(permessi, **altro):
        conosciuti = [p for p in permessi if p in PERMESSI[motore] or not p.startswith("clipboard-")]
        if conosciuti:
            concedi(conosciuti, **altro)

    contesto.grant_permissions = concedi_conosciuti
