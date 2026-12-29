"""Giro 14: la pagina di accesso parla del modulo verso cui si va; le pagine senza cantina hanno un titolo vero."""
import re

import pytest
from test_g4_accesso_vino_nuovo import mondo  # noqa: F401 - fixture condivisa

from tests.test_g6_sito_accesso import browser, stato  # noqa: F401 - fixture compresa

NEUTRA = "Gestisci i tuoi QR e le pagine che aprono, in modo semplice, ordinato e aggiornabile."
FRASI = {
    "vino": "Gestisci etichette digitali vino, QR code, lotti, crediti ed esportazioni in modo semplice, ordinato e aggiornabile.",
    "link": "Gestisci i tuoi QR Link e cambia la pagina che aprono senza ristamparli.",
    "biglietti": "Gestisci i biglietti da visita digitali e i loro QR, e scarica i file per la stampa.",
    "marketing": "Gestisci campagne e pagine promozionali con i loro QR.",
    "menu": "Gestisci il tuo menù digitale: aggiorna piatti e prezzi senza ristampare il QR.",
    "eventi": "Gestisci i programmi dei tuoi eventi e aggiorna orari e sale senza ristampare il QR.",
    "quiz": "Gestisci quiz e formazione con i loro QR.",
    "magazzino": "Gestisci gli articoli del magazzino e le loro ubicazioni con QR privati.",
}
PAGINE = {
    "vino": ("/app/dashboard", "/app/dashboard?q=greco", "/app/new-wine", "/app/new-wine-master", "/app/wine/7/retro", "/app/label/3",
             "/app/labels/search", "/app/wine-formats", "/app/modules/wine/activate", "/preview/ABC", "/app/ai/wine"),
    "link": ("/app/link", "/app/link/", "/app/link/new?kind=minipage", "/app/new-external", "/app/external/4", "/app/ai/link"),
    "biglietti": ("/app/business-cards", "/app/business-cards/ada/social", "/app/ai/vcard"),
    "marketing": ("/app/marketing", "/app/marketing/new#grafica", "/app/ai/marketing/prova?choice=1"),
    "menu": ("/app/menu", "/app/menu/new", "/app/ai/menu"),
    "eventi": ("/app/events", "/app/events/new", "/app/ai/events"),
    "quiz": ("/app/quiz", "/app/quiz/new", "/app/ai/quiz"),
    "magazzino": ("/app/warehouse", "/app/warehouse/new", "/app/ai/warehouse"),
}
SENZA_MODULO = ("", "/", "/app", "/app/start", "/app/billing", "/app/piani?sku=menu", "/app/invitations", "/studio", "/admin", "/login",
                "/app/billing?da=/app/menu", "/app/menuzzo", "/altro/menu", "/menu", "/app/ai", "/app/ai/altro", "/verify-email-required?next=/app/menu",
                "https://altrove.example.test/app/menu", "//altrove.example.test/app/menu", "/\\altrove.example.test/app/menu", "javascript:alert(1)")


def accesso(prossima):
    risposta = browser().get("/login", params={"next": prossima} if prossima else {})
    assert risposta.status_code == 200
    return risposta.text


def frase(html):
    """Il testo subito sotto il titolo della pagina."""
    return " ".join(re.search(r'(?s)Accedi a QRFACILE\s*</h1>\s*<div class="p"[^>]*>([^<]*)</div>', html)[1].split())


@pytest.mark.parametrize("modulo, prossima", [(m, p) for m, pagine in PAGINE.items() for p in pagine])
def test_la_frase_parla_del_modulo_chiesto(stato, modulo, prossima):  # noqa: F811
    stato.accesi = {"link"}
    assert frase(accesso(prossima)) == FRASI[modulo]


@pytest.mark.parametrize("prossima", SENZA_MODULO)
def test_senza_un_modulo_riconosciuto_la_frase_e_neutra(stato, prossima):  # noqa: F811
    stato.accesi = {"link"}
    assert frase(accesso(prossima)) == NEUTRA


def test_con_link_spento_non_si_parla_di_una_pagina_che_non_si_apre(stato):  # noqa: F811
    assert frase(accesso("/app/link/new")) == NEUTRA


@pytest.mark.parametrize("prossima", ["/app/menu/PAROLA-MIA", '/app/menu"><b>PAROLA-MIA</b>', "/app/PAROLA-MIA", "/app/quiz?x=<b>PAROLA-MIA</b>"])
def test_l_indirizzo_chiesto_non_si_legge_nella_pagina(stato, prossima):  # noqa: F811
    """Resta solo, come prima, nel campo nascosto che dopo l'accesso riporta alla pagina chiesta."""
    html = accesso(prossima)
    senza_campo, campi = re.subn(r'<input type="hidden" name="next" value="[^"<>]*">', "", html)
    assert campi == 1 and "PAROLA-MIA" not in senza_campo


@pytest.mark.parametrize("prossima", ["", "/app/menu"])
def test_la_pagina_di_accesso_ha_un_solo_titolo_principale(stato, prossima):  # noqa: F811
    assert re.findall(r"<h([1-6])\b", accesso(prossima)) == ["1"]


@pytest.mark.integration
@pytest.mark.parametrize("ruolo, titolo", [("admin", "Seleziona una cantina"), ("studio", "Inizia collegando una cantina"),
                                           ("collaborator", "Inizia collegando una cantina"), ("winery", "Nessuna cantina disponibile")])
def test_senza_cantina_la_pagina_ha_un_titolo_vero(mondo, ruolo, titolo):  # noqa: F811
    risposta = mondo.apre(mondo.persona(ruolo), "/app/dashboard")
    assert risposta.status_code == 200
    titoli = re.findall(r"(?s)<h([1-6])\b([^>]*)>(.*?)</h\1>", risposta.text)
    assert titoli == [("1", ' class="h1"', titolo)]
