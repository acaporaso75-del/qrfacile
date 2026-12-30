"""Formati ed EAN aperti senza indicare la cantina: ognuno arriva ai suoi formati o legge come sceglierla."""
from __future__ import annotations

import re

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from test_g4_accesso_vino_nuovo import mondo  # noqa: F401 - fixture condivisa

from qrfacile_app import gs1_ui, guide_pages, retro_ui

FORMATI, GUIDA, RETRO = "/app/wine-formats", "/guide", "/guide/retroetichetta"
SPIEGAZIONE = "I formati ed EAN si gestiscono da un account cantina o studio."


def app_di_prova(accesa):
    app = FastAPI()
    app.state.gs1_print = accesa
    app.include_router(guide_pages.router)
    if accesa:  # come main.py
        app.include_router(gs1_ui.router)
        app.include_router(retro_ui.router)
    return TestClient(app, follow_redirects=False)


@pytest.fixture
def sito(mondo):  # noqa: F811
    """Le pagine con la stampa GS1 accesa, aperte con una sessione vera."""
    def apre(persona, indirizzo):
        client = app_di_prova(True)
        if persona:
            gettone = f"prova-{persona['id']}"
            mondo.db.execute("INSERT INTO sessions VALUES (%s,%s,extract(epoch FROM now())::bigint) ON CONFLICT DO NOTHING",
                             (gettone, persona["id"]))
            # Un trigger azzera la verifica dei nuovi studi: qui si simula la verifica già fatta, come nelle prove con il browser.
            mondo.db.execute("UPDATE users SET email_verified=1 WHERE id=%s", (persona["id"],))
            client.cookies.set("session_token", gettone)
        return client.get(indirizzo)
    mondo.sito = apre
    return mondo


def cantine_proposte(html):
    return [int(n) for n in re.findall(r'href="/app/wine-formats\?winery_id=(\d+)"', html)]


@pytest.mark.integration
@pytest.mark.parametrize("ruolo", ["studio", "collaborator"])
def test_studio_e_collaboratore_scelgono_tra_le_cantine_che_possono_aprire(sito, ruolo):
    persona, sola_vista, revocata = sito.persona(ruolo), sito.cantina("Cantina Sola Vista"), sito.cantina("Cantina Estranea")
    sito.collega(persona, sito.mia)
    sito.collega(persona, sola_vista, crea=False)
    pagina = sito.sito(persona, FORMATI)
    assert pagina.status_code == 200
    assert "Scegli la cantina" in pagina.text and "Cantina Mia" in pagina.text
    assert cantine_proposte(pagina.text) == [sito.mia["id"]]
    assert sola_vista["nome"] not in pagina.text and revocata["nome"] not in pagina.text
    assert "<h1>Formati ed EAN</h1>" in sito.sito(persona, f"{FORMATI}?winery_id={sito.mia['id']}").text
    # I controlli della cantina restano quelli di prima.
    for vietata in (sola_vista, revocata):
        assert sito.sito(persona, f"{FORMATI}?winery_id={vietata['id']}").status_code == 403


@pytest.mark.integration
@pytest.mark.parametrize("ruolo", ["studio", "collaborator"])
def test_senza_una_cantina_adatta_si_legge_che_cosa_chiedere(sito, ruolo):
    persona = sito.persona(ruolo)
    sito.collega(persona, sito.mia, crea=False)
    pagina = sito.sito(persona, FORMATI)
    assert pagina.status_code == 200 and cantine_proposte(pagina.text) == []
    assert "Chiedi alla cantina il permesso di creare lotti" in pagina.text


@pytest.mark.integration
def test_admin_usa_la_cantina_attiva_o_legge_dove_sceglierla(sito):
    admin = sito.persona("admin")
    pagina = sito.sito(admin, FORMATI)
    assert pagina.status_code == 200
    assert "Scegli la cantina" in pagina.text and 'href="/admin"' in pagina.text
    sito.db.execute("UPDATE users SET admin_active_winery_id=%s WHERE id=%s", (sito.mia["id"], admin["id"]))
    pagina = sito.sito(admin, FORMATI)
    assert pagina.status_code == 200 and "<h1>Formati ed EAN</h1>" in pagina.text
    assert f'name="winery_id" value="{sito.mia["id"]}"' in pagina.text


@pytest.mark.integration
def test_cantina_visitatore_e_azienda_arrivano_dove_prima(sito):
    assert f'name="winery_id" value="{sito.mia["id"]}"' in sito.sito(sito.mia["titolare"], FORMATI).text
    senza_cantina = sito.sito(sito.persona("winery"), FORMATI)
    assert senza_cantina.status_code == 200 and "non ha ancora una cantina collegata" in senza_cantina.text
    visita = sito.sito(None, FORMATI)
    assert (visita.status_code, visita.headers["location"]) == (303, f"/login?next={FORMATI}")
    assert sito.sito(sito.persona("business"), FORMATI).status_code == 403


@pytest.mark.integration
@pytest.mark.parametrize("pagina", [GUIDA, RETRO])
def test_solo_all_azienda_non_si_propone_una_pagina_vietata(sito, pagina):
    azienda = sito.sito(sito.persona("business"), pagina)
    assert azienda.status_code == 200
    assert FORMATI not in azienda.text and azienda.text.count(SPIEGAZIONE) == 1
    altri = (None, sito.mia["titolare"], *(sito.persona(ruolo) for ruolo in ("studio", "collaborator", "admin")))
    for persona in altri:
        html = sito.sito(persona, pagina).text
        assert html.count(f'href="{FORMATI}"') == 1 and SPIEGAZIONE not in html


def test_a_funzione_spenta_nessun_collegamento_verso_pagine_assenti():
    client = app_di_prova(False)
    html = client.get(GUIDA).text
    assert "Manuali operativi QRFACILE" in html
    for assente in (FORMATI, RETRO, "#ean-cantina", "#retroetichetta", "#stampanti-cantina"):
        assert f'href="{assente}' not in html
    assert client.get(FORMATI).status_code == client.get(RETRO).status_code == 404
