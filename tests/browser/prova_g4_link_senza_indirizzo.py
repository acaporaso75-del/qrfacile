"""QR Link quando l'indirizzo pubblico dell'app non e' impostato: vale quello con cui si e' aperta la pagina."""
from __future__ import annotations

import subprocess

import pytest
from ambiente import BASE, SITO_FINTO
from moduli2_comuni import entrato
from playwright.sync_api import expect
from prova_moduli2_link_esterno import SCHEDA, crea
from strumenti import leggi_file, scarica
from strumenti_moduli import larghezza_in_piu, riga

pytestmark = pytest.mark.area("g4_link_senza_indirizzo")
# Destinazione come scritta nella matrice, per distinguerla da quella con l'indirizzo impostato.
DALLA_RICHIESTA = "{request.url.scheme}://{request.headers.get('host', 'localhost:8000')}/d/{r.get('slug')}"


@pytest.fixture(scope="session", autouse=True)
def app_senza_indirizzo_pubblico():
    """Le variabili di base non si cambiano dall'area: solo qui l'app parte con APP_BASE_URL vuoto."""
    tolti = []

    class Avvio(subprocess.Popen):
        def __init__(self, comando, *resto, **opzioni):
            if isinstance(comando, list) and any(str(v).startswith("APP_BASE_URL=") for v in comando):
                comando = ["APP_BASE_URL=" if str(v).startswith("APP_BASE_URL=") else v for v in comando]
                tolti.append(comando)
            super().__init__(comando, *resto, **opzioni)

    with pytest.MonkeyPatch.context() as cambio:
        cambio.setattr(subprocess, "Popen", Avvio)
        yield tolti


@pytest.mark.parametrize("ruolo", ["cantina", "studio", "collaboratore", "admin"])
def prova_g4_qr_link_senza_indirizzo_pubblico(nav, db, app_senza_indirizzo_pubblico, ruolo):
    page = nav.page
    assert len(app_senza_indirizzo_pubblico) == 1, "l'app deve essere partita senza indirizzo pubblico"
    entrato(nav, db, ruolo)
    numero = crea(page)
    pubblico = f"{BASE}/d/{riga(db, numero)['slug']}"
    assert larghezza_in_piu(nav, page) == 0
    for nome in ("Prova il QR", pubblico):
        with nav.controllo(SCHEDA, nome, "si apre la destinazione in un'altra scheda", ruolo, destinazione=DALLA_RICHIESTA):
            with nav.contesto.expect_page() as nuova:
                page.get_by_role("link", name=nome, exact=True).click()
            expect(nuova.value).to_have_url(f"{SITO_FINTO}/estate")
            expect(nuova.value.get_by_role("heading", level=1)).to_have_text("Listino /estate")
            nuova.value.close()
    telefono = nav.nuovo_contesto().new_page()
    for nome in ("Scarica PDF per la stampa", "Scarica immagine PNG"):
        with nav.controllo(SCHEDA, nome, "il QR letto dal file apre la destinazione, senza accesso", ruolo):
            letto = leggi_file(nav, *scarica(page, page.get_by_role("link", name=nome, exact=True)))
            assert letto == pubblico
            telefono.goto(letto)
            expect(telefono).to_have_url(f"{SITO_FINTO}/estate")
            expect(telefono.get_by_role("heading", level=1)).to_have_text("Listino /estate")
