"""Vetrine e prezzi: un solo «Accedi» in testata, scritto e cambiato in un posto solo, e chi vede le condizioni di acquisto."""
from __future__ import annotations

import re

import pytest

from qrfacile_app import pricing_config
from qrfacile_app.checkout_ui import paypal_checkout_form
from tests.test_billing_paypal_checkout import _request
from tests.test_button_matrix import vera  # noqa: F401 - la matrice dell'app vera
from tests.test_g4_admin_avvisi import credits_page
from tests.test_g6_sito_accesso import AREA, AREE, VETRINE, browser, stato, utente  # noqa: F401 - fixture compresa

PULSANTE = '<a class="btn" href="/login">Accedi</a>'
CONDIZIONI = (">condizioni di acquisto</a>", ">richiedi preventivo</a>")
SENZA_PACCHETTI = ("studio", "collaborator", "business", "admin")


def intestazione(html):
    return re.search(r'<div class="topbar public-topbar.*?(?=<main)', html, re.S)[0]


# --- un solo «Accedi» -------------------------------------------------------------------------


@pytest.mark.parametrize("pagina", [*VETRINE, "/wine", "/pricing"])
def test_la_matrice_riconosce_accedi(vera, pagina):  # noqa: F811
    """Due voci uguali nella stessa pagina non si distinguono: nessuna prova del browser varrebbe per l'una o per l'altra."""
    voci = [e for e in vera["elementi"] if e["in_uso"] == "si" and e["testo"] == "Accedi" and pagina in e["pagine"]
            and e["file"] in ("qrfacile_app/landing_routes.py", "qrfacile_app/pricing_ui.py", "qrfacile_app/auth_routes.py", "qrfacile_app/ui_shell.py")]
    # i prezzi hanno i loro pulsanti e non quelli della testata comune, in ui_shell.py; in /wine c'e' «Apri QRFacile Wine»
    assert len(voci) == (pagina != "/wine"), [(e["id"], e["file"], e["riga"]) for e in voci]


@pytest.mark.parametrize("accesi", [set(), {"link", "link_sales_it"}, {"menu", "quiz", "warehouse", "events", "link"}], ids=["spenti", "link", "tutti"])
@pytest.mark.parametrize("ruolo, area", AREE.items())
def test_a_chi_e_entrato_cambia_solo_accedi(stato, accesi, ruolo, area):  # noqa: F811
    stato.accesi, viste = accesi, 0
    for pagina in (*VETRINE, "/wine"):
        stato.utente = None
        fuori = browser().get(pagina)
        stato.utente = utente(ruolo)
        dentro = browser("buona").get(pagina)
        assert fuori.status_code == dentro.status_code
        if fuori.status_code == 303:  # modulo acceso: si va nell'area riservata
            assert fuori.headers["location"] == dentro.headers["location"]
            continue
        viste += 1
        assert (PULSANTE in intestazione(fuori.text)) is (pagina != "/wine") and 'btn-primary" href="/login"' not in fuori.text, pagina
        assert dentro.text == fuori.text.replace(PULSANTE, f'<a class="btn" href="{area}">{AREA}</a>'), pagina
        assert fuori.headers["vary"] == dentro.headers["vary"] == "Cookie"
        assert "cache-control" not in fuori.headers and dentro.headers["cache-control"] == "private, no-store"
    assert viste >= 3


@pytest.mark.parametrize("ruolo, area", AREE.items())
def test_nella_testata_dei_prezzi_resta_solo_la_tua_area(stato, monkeypatch, ruolo, area):  # noqa: F811
    monkeypatch.setenv("PAYPAL_MODE", "sandbox")
    fuori = browser().get("/pricing")
    stato.utente = utente(ruolo)
    dentro = browser("buona").get("/pricing")
    assert intestazione(fuori.text).count(PULSANTE) == 1 and "href='/login'" not in fuori.text
    # Chi è già entrato non deve più registrarsi: al posto dei tre pulsanti trova solo la sua area.
    pulsanti = (PULSANTE + " <a class='btn btn-primary' href='/register-winery'>Registrati come Cantina</a>"
                " <a class='btn' href='/register-studio'>Registrati come Studio Grafico</a>")
    assert intestazione(fuori.text).count(pulsanti) == 1
    assert intestazione(dentro.text) == intestazione(fuori.text).replace(pulsanti, f'<a class="btn" href="{area}">{AREA}</a>')
    assert fuori.headers["vary"] == dentro.headers["vary"] == "Cookie"
    assert "cache-control" not in fuori.headers and dentro.headers["cache-control"] == "private, no-store"


@pytest.mark.parametrize("vendite", ["sandbox", "live"])
@pytest.mark.parametrize("ruolo", AREE)
def test_chi_e_entrato_non_legge_l_invito_a_registrarsi(stato, monkeypatch, ruolo, vendite):  # noqa: F811
    """«Inizia gratis · alla registrazione» serve a chi non ha un account. Il resto dei prezzi resta parola per parola."""
    monkeypatch.setenv("PAYPAL_MODE", vendite)
    riquadro = re.compile(r'<section class="freeBanner">.*?</section>\s*', re.S)
    for sessione in ("", "scaduta"):
        fuori = browser(sessione).get("/pricing").text
        assert len(riquadro.findall(fuori)) == 1 and ">Inizia gratis</a>" in riquadro.search(fuori)[0]
    stato.utente = utente(ruolo)
    dentro = browser("buona").get("/pricing").text
    assert not riquadro.search(dentro) and "Inizia gratis" not in dentro and "alla registrazione" not in dentro
    fuori = browser().get("/pricing").text

    def resto(html):  # le schede dei pacchetti cambiano con il ruolo: le controlla test_g7_prezzi.py
        html = riquadro.sub("", html).replace(intestazione(html), "")
        return re.sub(r'<article class="priceCard.*?</article>', "", html, flags=re.S).split()

    assert resto(dentro) == resto(fuori)


# --- condizioni di acquisto e pagamento --------------------------------------------------------


@pytest.mark.parametrize("vendite", ["sandbox", "live"])
@pytest.mark.parametrize("ruolo", SENZA_PACCHETTI)
def test_chi_non_compra_pacchetti_vino_non_trova_le_condizioni(stato, monkeypatch, ruolo, vendite):  # noqa: F811
    """Le tre pagine che scrivono il modulo di pagamento: prezzi, crediti e area dello studio."""
    monkeypatch.setenv("PAYPAL_MODE", vendite)
    stato.utente = utente(ruolo)
    prezzi = browser("buona").get("/pricing").text
    assert 'class="priceCard' in prezzi and not any(voce in prezzi for voce in CONDIZIONI)
    crediti = credits_page(monkeypatch, "studio" if ruolo == "collaborator" else ruolo, link=True)
    assert "QR Link 10" in crediti and not any(voce in crediti for voce in CONDIZIONI)
    # nell'area dello studio il modulo c'e' solo per il vecchio pacchetto, che non e' un pacchetto vino in vendita
    vecchio = paypal_checkout_form(_request("/studio/winery/7"), pack="unlimited", billing_winery_id=7, disabled=True)
    assert "<form" in vecchio and not any(voce in vecchio for voce in CONDIZIONI)


@pytest.mark.parametrize("sessione, ruolo", [("", None), ("buona", "winery")], ids=["visitatore", "cantina"])
def test_chi_puo_comprare_trova_le_condizioni(stato, monkeypatch, sessione, ruolo):  # noqa: F811
    monkeypatch.setenv("PAYPAL_MODE", "sandbox")
    stato.utente = utente(ruolo) if ruolo else None
    html = browser(sessione).get("/pricing").text
    assert all(html.count(voce) == len(pricing_config.list_qr_packs()) for voce in CONDIZIONI)


def test_con_la_sessione_scaduta_il_pagamento_chiede_di_entrare(stato, monkeypatch):  # noqa: F811
    """Unico caso in cui un visitatore trova il modulo di /paypal/start: il server lo rimanda sempre all'accesso."""
    monkeypatch.setenv("PAYPAL_MODE", "sandbox")
    assert 'action="/paypal/start"' not in browser().get("/pricing").text
    scaduta = browser("scaduta")
    assert scaduta.get("/pricing").text.count('action="/paypal/start"') == len(pricing_config.list_qr_packs())
    risposta = scaduta.post("/paypal/start", data={"pack": "start"}, headers={"Referer": "https://testserver/pricing"})
    assert (risposta.status_code, risposta.headers["location"]) == (303, "/login?next=/pricing&expired=1")
