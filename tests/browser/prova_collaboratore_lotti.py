"""Area collaboratore, creazione: vini, lotti ed etichette con il permesso di creare, e il rifiuto senza."""
from __future__ import annotations

import re

import pytest
from aiuti_collaboratore import (  # noqa: F401 - fixture comprese
    RUOLO, affida, altra_cantina, collaboratore, collega_persona, crea_lotto, incarico, scade,
)
from aiuti_etichette import crea_etichetta, crea_vino, entra, prepara  # noqa: F401 - prepara e' una fixture
from ambiente import VINO
from playwright.sync_api import expect
from strumenti import crediti

pytestmark = pytest.mark.area("collaboratore_lotti")
LOTTO, MASTER, ETICHETTA = "/app/new-wine", "/app/new-wine-master", "/app/new-label"
CREA = "Crea il lotto (usa 1 QR)"


@pytest.fixture
def creatore(db, cantina, collaboratore):  # noqa: F811
    """Collaboratore che per la cantina può vedere, modificare e creare."""
    collega_persona(db, cantina, collaboratore, crea=True)
    return collaboratore


def lotti(db, cantina):
    return db.execute("SELECT id FROM qr_wines WHERE winery_id=%s ORDER BY id", (cantina["cantina_id"],)).fetchall()


def vini(db, cantina):
    return [r["name"] for r in db.execute("SELECT name FROM wines_master WHERE winery_id=%s ORDER BY id", (cantina["cantina_id"],))]


def scegli_cantina(page, cantina):
    """Nel nuovo lotto la scelta della cantina ricarica la pagina con i suoi vini."""
    page.get_by_label("Cantina", exact=True).select_option(str(cantina["cantina_id"]))
    expect(page).to_have_url(re.compile(f"winery_id={cantina['cantina_id']}"))


def prova_crea_il_vino(nav, db, cantina, creatore):
    page = nav.page
    entra(nav, creatore)
    page.goto(MASTER)
    with nav.controllo(MASTER, "Crea etichetta", "senza nome il browser ferma l'invio", RUOLO):
        page.get_by_role("button", name="Crea etichetta", exact=True).click()
        assert page.get_by_label("Nome etichetta/prodotto", exact=True).evaluate("e => e.validity.valueMissing") and vini(db, cantina) == []
    with nav.controllo(MASTER, "Crea etichetta", "soli spazi: chiede il nome e non salva", RUOLO):
        page.get_by_label("Nome etichetta/prodotto", exact=True).fill("   ")
        page.get_by_role("button", name="Crea etichetta", exact=True).click()
        expect(page.get_by_text("Nome obbligatorio")).to_be_visible()
        assert vini(db, cantina) == []
    with nav.controllo(MASTER, "Crea etichetta", "vino salvato per la cantina e già scelto nel nuovo lotto", RUOLO):
        page.get_by_label("Nome etichetta/prodotto", exact=True).fill(VINO)
        page.get_by_role("button", name="Crea etichetta", exact=True).click()
        expect(page).to_have_url(re.compile(r"/app/new-wine\?winery_id="))
        assert vini(db, cantina) == [VINO]
        expect(page.locator("#wine-master-id option:checked")).to_have_text(VINO)
    nav.ammetti("422")
    with nav.controllo(LOTTO, CREA, "volume sbagliato: lo spiega, tiene i dati e non usa QR", RUOLO):
        page.get_by_label("Codice lotto").fill("C-01")
        page.get_by_label("Volume in ml").fill("0")
        page.get_by_role("button", name=CREA).click()
        expect(page.get_by_role("alert")).to_contain_text("Scrivi il volume in ml")
        expect(page.get_by_label("Codice lotto")).to_have_value("C-01")
        assert lotti(db, cantina) == [] and crediti(db, cantina) == 3


def prova_crea_l_etichetta(nav, db, cantina, creatore):
    page, wine_id = nav.page, crea_lotto(db, cantina, VINO, "E1")
    entra(nav, creatore)
    page.goto(f"{ETICHETTA}?wine_id={wine_id}")
    with nav.controllo(ETICHETTA, "Crea etichetta", "etichetta creata e affidata a chi l'ha creata, mai con la pubblicazione", RUOLO):
        page.get_by_label("Tipo etichetta").select_option("back")
        page.get_by_label("Lingua", exact=True).select_option("en")
        page.get_by_label("Nome interno opzionale").fill("Retro per l'estero")
        page.get_by_role("button", name="Crea etichetta", exact=True).click()
        expect(page).to_have_url(re.compile(r"/app/label/\d+$"))
        numero = int(page.url.rsplit("/", 1)[1])
        riga = db.execute("SELECT wine_id, label_type, language, title_override, public_enabled FROM wine_labels WHERE id=%s", (numero,)).fetchone()
        assert tuple(riga.values()) == (wine_id, "back", "en", "Retro per l'estero", False)
        incarichi = db.execute("SELECT collaborator_user_id, can_view, can_edit, can_media, can_publish FROM label_collaborators WHERE wine_label_id=%s AND active", (numero,)).fetchall()
        assert [tuple(r.values()) for r in incarichi] == [(creatore["id"], True, True, True, False)]
        page.goto("/app/dashboard")
        expect(page.locator(f"#wine-{wine_id}")).to_be_visible()


def prova_scelta_della_cantina(nav, db, cantina, altra_cantina, creatore):  # noqa: F811
    page = nav.page
    collega_persona(db, altra_cantina, creatore, crea=False)
    crea_vino(db, cantina, "Coda di Volpe")
    entra(nav, creatore)
    page.goto(LOTTO)
    with nav.controllo(LOTTO, "Cantina", "scelta la cantina si vedono i suoi vini e i QR che le restano", RUOLO):
        scegli_cantina(page, cantina)
        expect(page.locator("#wine-master-id option:checked")).to_have_text("Coda di Volpe")
        expect(page.locator(".newWineCreditValue")).to_have_text("3")
    with nav.controllo(LOTTO, "Cantina", "dove non può creare, i QR della cantina non si vedono", RUOLO):
        scegli_cantina(page, altra_cantina)
        expect(page.locator(".newWineCreditValue")).to_have_count(0)
    with nav.controllo(LOTTO, "Crea il vino", "cantina senza vini: il lotto è bloccato e si va a creare il vino", RUOLO):
        expect(page.get_by_role("button", name=CREA)).to_be_disabled()
        page.get_by_role("link", name="Crea il vino", exact=True).click()
        expect(page).to_have_url(re.compile(f"{MASTER}$"))
        expect(page.get_by_label("Nome etichetta/prodotto", exact=True)).to_be_visible()
    nav.ammetti("403")
    with nav.controllo(MASTER, "Crea etichetta", "per la cantina senza permesso di creare: rifiutato, niente salvato", RUOLO):
        page.get_by_label("Cantina", exact=True).select_option(str(altra_cantina["cantina_id"]))
        page.get_by_label("Nome etichetta/prodotto", exact=True).fill("Vino non permesso")
        page.get_by_role("button", name="Crea etichetta", exact=True).click()
        expect(page.get_by_role("heading", name="Accesso non consentito")).to_be_visible()
        assert vini(db, altra_cantina) == []


def toglie_qr(db, cantina, quanti):
    db.execute("INSERT INTO credit_ledger (user_id, credit_type, delta, reason, ref_table, ref_id, created_at) VALUES (%s,'wine',%s,'prova','users',%s,1)",
               (cantina["id"], -quanti, cantina["id"]))


def prova_qr_finiti(nav, db, cantina, creatore):
    page = nav.page
    crea_vino(db, cantina)
    toglie_qr(db, cantina, 2)
    entra(nav, creatore)
    nav.ammetti("409")
    page.goto(f"{LOTTO}?winery_id={cantina['cantina_id']}")
    with nav.controllo(LOTTO, "Crea il lotto (usa 2 QR)", "ne resta uno solo: dice di chiederli alla cantina e non crea", RUOLO):
        page.get_by_label("Codice lotto").fill("Q-25")
        page.get_by_label("Durata QR vino").select_option("25")
        page.get_by_role("button", name="Crea il lotto (usa 2 QR)").click()
        expect(page.get_by_role("alert")).to_contain_text("La cantina non ha abbastanza QR vino: chiedile di acquistarne.")
        expect(page.get_by_label("Codice lotto")).to_have_value("Q-25")
        assert lotti(db, cantina) == [] and crediti(db, cantina) == 1
    toglie_qr(db, cantina, 1)
    page.goto(f"{LOTTO}?winery_id={cantina['cantina_id']}")
    with nav.controllo(LOTTO, CREA, "QR finiti: lo spiega e non crea", RUOLO):
        page.get_by_role("button", name=CREA).click()
        expect(page.get_by_role("alert")).to_contain_text("La cantina non ha QR vino disponibili: chiedile di acquistarne.")
        assert lotti(db, cantina) == [] and crediti(db, cantina) == 0


def prova_senza_permesso_di_creare(nav, db, cantina, incarico, collaboratore):  # noqa: F811
    page, dati = nav.page, incarico("bozza")
    entra(nav, collaboratore)
    nav.ammetti("403")
    negato = page.get_by_role("heading", name="Accesso non consentito")
    page.goto(MASTER)
    with nav.controllo(MASTER, "Crea etichetta", "senza permesso di creare: rifiutato con la spiegazione", RUOLO):
        page.get_by_label("Nome etichetta/prodotto", exact=True).fill("Vino non permesso")
        page.get_by_role("button", name="Crea etichetta", exact=True).click()
        expect(negato).to_be_visible()
        assert vini(db, cantina) == [VINO]
    page.goto(f"{LOTTO}?winery_id={cantina['cantina_id']}")
    with nav.controllo(LOTTO, CREA, "senza permesso di creare: nessun lotto e nessun QR usato", RUOLO):
        page.get_by_role("button", name=CREA).click()
        expect(negato).to_be_visible()
        assert len(lotti(db, cantina)) == 1 and crediti(db, cantina) == 3
    page.goto(f"{ETICHETTA}?wine_id={dati['w']}")
    with nav.controllo(ETICHETTA, "Crea etichetta", "senza permesso di creare: nessuna etichetta in più", RUOLO):
        page.get_by_role("button", name="Crea etichetta", exact=True).click()
        expect(negato).to_be_visible()
        assert db.execute("SELECT count(*) AS n FROM wine_labels WHERE wine_id=%s", (dati["w"],)).fetchone()["n"] == 1


@pytest.mark.parametrize("pagina, elemento", [(MASTER, "Crea etichetta"), (LOTTO, CREA), (ETICHETTA, "Crea etichetta")], ids=["vino", "lotto", "etichetta"])
def prova_sessione_scaduta(nav, db, cantina, creatore, pagina, elemento):
    page = nav.page
    crea_vino(db, cantina)
    crea_lotto(db, cantina, VINO, "S1")
    entra(nav, creatore)
    page.goto(f"{pagina}?winery_id={cantina['cantina_id']}")
    if pagina == MASTER:
        page.get_by_label("Nome etichetta/prodotto", exact=True).fill("Vino tardivo")
    scade(db, creatore)
    with nav.controllo(pagina, elemento, "sessione scaduta: si torna all'accesso e niente è creato", RUOLO):
        page.get_by_role("button", name=elemento, exact=True).click()
        expect(page).to_have_url(re.compile("/login"))
        expect(page.get_by_text("La sessione è scaduta. Accedi di nuovo.")).to_be_visible()
        assert vini(db, cantina) == [VINO] and len(lotti(db, cantina)) == 1 and crediti(db, cantina) == 3
        assert db.execute("SELECT count(*) AS n FROM wine_labels WHERE winery_id=%s", (cantina["cantina_id"],)).fetchone()["n"] == 0


def prova_elenco_dei_lotti_per_l_etichetta(nav, db, cantina, creatore):
    page = nav.page
    affidato, altrui = crea_lotto(db, cantina, "Lotto Mio", "M1"), crea_lotto(db, cantina, "Lotto di Altri", "A1")
    affida(db, crea_etichetta(db, cantina, affidato), creatore)
    crea_etichetta(db, cantina, altrui)
    entra(nav, creatore)
    page.goto(ETICHETTA)
    with nav.controllo(ETICHETTA, "Lotto", "si scelgono solo i lotti su cui lavora, senza nomi di studi", RUOLO):
        valori = [o.get_attribute("value") for o in page.get_by_label("Lotto", exact=True).locator("option").all()]
        assert valori == [str(affidato)]
        expect(page.locator("details.newWineStudioDetails")).to_have_count(0)
