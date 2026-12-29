"""Pagine del vino mai fotografate: ogni passo dei dati, riquadri aperti, piano, storico, sessione scaduta."""
from __future__ import annotations

import re

import psycopg
import pytest
from aiuti_cantina import chiudi_sessioni, sessione_scaduta
from aiuti_etichette import Errori, entra, prepara  # noqa: F401 - prepara e' una fixture
from ambiente import BASE
from area_g9_aspetto_scatti import ALTRE_MISURE, foto
from passi_comuni2 import da_lavoro, persona, tabella_commissioni
from playwright.sync_api import expect

pytestmark = pytest.mark.area("g9_aspetto_vino")
RUOLO = "cantina"
APERTE = {
    "scheda": "/app/wine/{w}", "export": "/app/wine/{w}/export", "immagini": "/app/wine/{w}/images", "report": "/app/wine/{w}/compliance-report",
    "piano": "/app/wine/{w}/compliance-advisor", "accessi": "/app/wine/{w}/access-center", "etichetta-accessi": "/app/label/{l}/acl",
    "etichetta-storia": "/app/label/{l}/history", "etichetta-dati": "/app/label/{l}/compliance", "etichetta-immagine": "/app/label/{l}/image",
    "tipografia": "/app/print/send?slug={slug}", "tipografia-inviata": "/app/print/send?slug={slug}&sent=1", "tipografia-senza-qr": "/app/print/send",
    "copia-lotti": "/app/bulk/clone", "cruscotto": "/app/dashboard", "cruscotto-completo": "/app/dashboard?view=full",
    "anteprima": "/preview/{slug}", "nuovo-lotto": "/app/new-wine", "impostazioni": "/app/winery/settings",
}


@pytest.fixture(scope="session", autouse=True)
def commissioni(dsn):
    tabella_commissioni(dsn)
    with psycopg.connect(dsn, autocommit=True) as db:  # come in prova_etichette: lo schema di prova non ha lo storico
        db.execute("""CREATE TABLE IF NOT EXISTS wine_label_history (
            id BIGSERIAL PRIMARY KEY, wine_label_id BIGINT NOT NULL REFERENCES wine_labels(id) ON DELETE CASCADE,
            actor_user_id BIGINT, action TEXT, snapshot JSONB, created_at BIGINT NOT NULL)""")


@pytest.mark.parametrize("stato", ["bozza", "completo"])
def prova_g9_dati_a_ogni_passo(nav, cantina, prepara, stato):  # noqa: F811
    dati = prepara(stato)
    entra(nav, cantina)
    with Errori() as errori:
        for passo in ("ingredienti", "nutrizione", "riciclabilita"):
            foto(nav, errori, RUOLO, f"dati-{passo}-{stato}", f"/app/wine/{dati['w']}/compliance#{passo}", aperti=True)
        nav.page.get_by_role("tab", name="Altre opzioni").click()
        foto(nav, errori, RUOLO, f"dati-altre-opzioni-{stato}", aperti=True)


@pytest.mark.parametrize("stato", ["bozza", "pubblicato"])
def prova_g9_riquadri_aperti(nav, db, cantina, prepara, stato):  # noqa: F811
    dati = prepara(stato)
    db.execute("INSERT INTO wine_label_history (wine_label_id, actor_user_id, action, snapshot, created_at) VALUES (%s,%s,'prova','{}',1)",
               (dati["l"], cantina["id"]))
    entra(nav, cantina)
    with Errori() as errori:
        for nome, indirizzo in APERTE.items():
            foto(nav, errori, RUOLO, f"{nome}-{stato}-aperto", indirizzo.format(**dati), aperti=True)


def prova_g9_storico_delle_verifiche(nav, cantina, prepara):  # noqa: F811
    page, dati = nav.page, prepara("completo")
    entra(nav, cantina)
    with Errori() as errori:
        foto(nav, errori, RUOLO, "storico-vuoto", f"/app/wine/{dati['w']}/compliance-replays")
        for _ in range(2):
            page.get_by_role("button", name="Salva verifica corrente nello storico").click()
            expect(page.get_by_role("link", name="Apri dettaglio").first).to_be_visible()
        foto(nav, errori, RUOLO, "storico", f"/app/wine/{dati['w']}/compliance-replays", aperti=True)
        page.get_by_role("link", name="Apri dettaglio").first.click()
        foto(nav, errori, RUOLO, "storico-dettaglio")
        # Difetto gia' noto e segnalato (wine_compliance_replay_ui.py, di un altro agente): il codice lungo dei dettagli
        # tecnici esce dallo schermo del telefono. Si ammette solo quello: ogni altra cosa che esce fa fallire la prova.
        noto = Errori()
        foto(nav, noto, RUOLO, "storico-dettaglio-aperto", aperti=True)
        for trovato in noto.trovati:
            with errori.voce("storico-dettaglio-aperto"):
                assert "scorre di lato" in trovato and trovato.count("[['code'") == 1 and "], [" not in trovato, trovato


@pytest.mark.parametrize("ruolo", ["cantina", "studio", "collaboratore"])
def prova_g9_dati_dell_etichetta(nav, db, cantina, prepara, ruolo):  # noqa: F811
    """I dati obbligatori sono del lotto: la pagina dell'etichetta non deve dire che mancano, ma portare dove sono."""
    page, dati = nav.page, prepara("pubblicato")
    account = cantina if ruolo == "cantina" else persona(db, ruolo)
    if ruolo != "cantina":
        da_lavoro(db, account, cantina, dati["l"])
    entra(nav, account)
    with nav.controllo("/app/label/…/compliance", "Apri i dati obbligatori", "nessun «Nessun allergene» e si aprono i dati del lotto", ruolo):
        page.goto(f"/app/label/{dati['l']}/compliance")
        for falso in ("Nessun ingrediente", "Nessun allergene", "Nessun dato riciclo"):
            expect(page.get_by_text(falso)).to_have_count(0)
        page.get_by_role("link", name="Apri i dati obbligatori", exact=True).click()
        expect(page).to_have_url(f"{BASE}/app/wine/{dati['w']}/compliance")
        expect(page.get_by_text("Solfiti").first).to_be_visible()


def prova_g9_la_misura_vede_un_pulsante_sopra_il_testo(nav):
    """Guasto messo apposta: se la misura non lo vedesse, «nessun pulsante sopra i testi» varrebbe poco."""
    page = nav.page
    pagina = "<div style='position:relative;font:16px sans-serif'><p style='margin:0'>Falanghina Colle Alto</p><button style='position:absolute;left:20px;top:SU'>Apri</button></div>"
    page.set_content(pagina.replace("SU", "0"))
    assert page.evaluate(ALTRE_MISURE)["coperti"][0][0] == "Falanghina Colle Alto"
    page.set_content(pagina.replace("SU", "40px"))
    assert page.evaluate(ALTRE_MISURE)["coperti"] == []


@pytest.mark.parametrize("ruolo", ["studio", "collaboratore"])
def prova_g9_chi_lavora_per_la_cantina(nav, db, cantina, prepara, ruolo):  # noqa: F811
    dati, account = prepara("pubblicato"), persona(db, ruolo)
    da_lavoro(db, account, cantina, dati["l"])
    entra(nav, account)
    with Errori() as errori:
        for nome, indirizzo in {"area": "/studio", "scheda": "/app/wine/{w}", "nuovo-lotto": "/app/new-wine", "etichetta": "/app/label/{l}",
                                "dati": "/app/wine/{w}/compliance#nutrizione", "report": "/app/wine/{w}/compliance-report"}.items():
            foto(nav, errori, ruolo, f"{nome}-aperto", indirizzo.format(**dati), aperti=True)


def prova_g9_sessione_scaduta_davvero(nav, db, cantina, prepara):  # noqa: F811
    page, dati = nav.page, prepara("bozza")
    entra(nav, cantina)
    page.goto(f"/app/wine/{dati['w']}/review")
    chiudi_sessioni(db, cantina)
    with Errori() as errori:
        page.goto(f"/app/wine/{dati['w']}/images")
        expect(page).to_have_url(re.compile("/login"))
        sessione_scaduta(page)
        foto(nav, errori, "visitatore", "sessione-scaduta")
