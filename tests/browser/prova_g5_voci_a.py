"""Collegamenti mai premuti: registrazione dall'accesso, richiesta all'assistenza, anteprime sul fotovoltaico, QR di prova.

Gli stili AI proposti sono finti e fissi (avvio_g4_ai): si provano i collegamenti, non la qualita' della scelta.
"""
from __future__ import annotations

import pytest
from ambiente import BASE
from area_g4_ai import NOMI, PROPOSTE, bozze, qr_di_prova
from area_g7_testata import avviso_account
from grafica_comuni2 import scegli_grafica, tabelle_della_grafica
from passi_admin_studio import entra
from passi_comuni2 import RUOLI, persona
from playwright.sync_api import expect
from strumenti_moduli import accendi, compila, larghezza_in_piu, siti_finti

pytestmark = pytest.mark.area("g5_voci_a")
# Destinazione scritta nella matrice: distingue questo link dalla sua variante senza indirizzo privato, che l'app non mostra.
VISITATORE = "{os.getenv('QRFACILE_PRIVATE_ORIGIN', '')}/prova-ai/{key}/{row['slug']}"


@pytest.fixture(scope="session", autouse=True)
def pronto(dsn):
    tabelle_della_grafica(dsn)
    accendi(dsn, "link")


@pytest.mark.parametrize("ruolo", ["visitatore", *RUOLI])
def prova_dall_accesso_alla_registrazione_aziendale(nav, db, ruolo):
    page, elemento = nav.page, "Registrati come Azienda o Professionista"
    if ruolo != "visitatore":
        entra(nav, persona(db, ruolo))
    page.goto("/login")
    if ruolo != "visitatore":
        # Chi e' gia' entrato non vede piu' questa pagina: legge quale account e' aperto.
        avviso_account(page)
        expect(page.get_by_role("link", name=elemento, exact=True)).to_have_count(0)
        return
    assert larghezza_in_piu(nav, page) == 0
    with nav.controllo("/login", elemento, "si apre la registrazione delle aziende", ruolo):
        page.get_by_role("link", name=elemento, exact=True).click()
        expect(page).to_have_url(f"{BASE}/register-business")
        expect(page).to_have_title("QRFACILE · Registrazione aziende")
        expect(page.get_by_label("Nome dell'attività o tuo nome")).to_be_visible()


@pytest.mark.parametrize("richiesta", ["Preventivo retroetichetta", "Retroetichetta - Birra"])
def prova_email_con_la_richiesta(nav, richiesta):
    """Non si apre nessuna posta: si controlla l'indirizzo esatto che il browser ha provato ad aprire."""
    page, codificata = nav.page, richiesta.replace(" ", "%20")
    indirizzo = f"mailto:info@enolab.it?subject=QRFacile%20-%20{codificata}"
    page.goto(f"/support?subject={codificata}")
    expect(page.get_by_text(f"Richiesta: {richiesta}", exact=True)).to_be_visible()
    nav.ammetti(f"richiesta esterna non riuscita: {indirizzo}")
    with nav.controllo("/support", "info@enolab.it", f"apre {indirizzo}", "visitatore"):
        with page.expect_event("requestfailed", lambda r: r.url == indirizzo):
            page.get_by_role("link", name="info@enolab.it", exact=True).click()
        expect(page).to_have_url(f"{BASE}/support?subject={codificata}")


INVITI = ("Scopri il fotovoltaico", "Parliamo del progetto", "Approfondisci l’accumulo")


@pytest.mark.parametrize("modulo", ["link", "marketing"])
@pytest.mark.parametrize("ruolo", RUOLI)
def prova_anteprime_sul_fotovoltaico(nav, db, ruolo, modulo):
    """Con un'attivita' del fotovoltaico ogni proposta ha il suo invito, che apre proprio quella proposta."""
    page, account, bozza = nav.page, persona(db, ruolo), f"/app/ai/{modulo}"
    entra(nav, account)
    page.goto(bozza)
    compila(page, {"company": "Sole Prova", "brief": "Impianti fotovoltaici per le imprese", "title": "Energia nuova",
                   "left1": "Sopralluogo", "right1": "Gratuito", "left2": "Zona", "right2": "Benevento"})
    page.get_by_role("button", name="Salva e genera tre proposte", exact=True).click()
    expect(page.locator(".concept h3")).to_have_text(["Energia nuova"] * 3)
    assert bozze(db, account, modulo)[-1]["prompt"]["topic"] == "solar"
    assert larghezza_in_piu(nav, page) == 0
    for numero, invito in enumerate(INVITI):
        page.goto(bozza)
        elemento = f"Personalizza · {invito} →"
        with nav.controllo(bozza, elemento, f"si personalizza la proposta {numero + 1}", ruolo):
            page.locator(".concept").nth(numero).get_by_role("link", name=elemento, exact=True).click()
            expect(page).to_have_url(f"{BASE}{bozza}/prova?choice={numero}")
            expect(page.get_by_role("heading", level=1)).to_have_text("2 di 4 · Personalizza")
            expect(page.get_by_text(f"Grafica {PROPOSTE[numero]} · Sole Prova", exact=True)).to_be_visible()


@pytest.mark.parametrize("ruolo", RUOLI)
def prova_apri_il_qr_di_prova_come_visitatore(nav, db, ruolo):
    page, account = nav.page, persona(db, ruolo)
    siti_finti(nav.contesto, "sito.example.test")
    entra(nav, account)
    scegli_grafica(db, account, "link")
    page.goto("/app/ai/link/prova?choice=2")
    compila(page, {"title": "Uscita di prova", "kind": "site", "label": "Vedi il catalogo", "target": "https://sito.example.test/catalogo"})
    page.get_by_role("button", name="Salva e prova la pagina →", exact=True).click()
    page.get_by_role("button", name="Genera il QR di prova · 0 €", exact=True).click()
    expect(page).to_have_url(f"{BASE}/app/ai/link/prova/qr")
    qr, = qr_di_prova(db, account)
    with nav.controllo("/app/ai/link/prova/qr", "Apri come visitatore", "si apre la pagina del QR con il titolo salvato", ruolo, VISITATORE):
        page.get_by_role("link", name="Apri come visitatore", exact=True).click()
        expect(page).to_have_url(f"{BASE}/prova-ai/link/{qr['slug']}")
        expect(page.locator(".phone h3")).to_have_text("Uscita di prova")
        expect(page.get_by_text(f"Prova privata · {NOMI['link']}", exact=True)).to_be_visible()
    assert larghezza_in_piu(nav, page) == 0
