"""Shield nel browser: due approvazioni insieme, secondo fattore non configurato, campo del codice. E gli incassi nel pannello."""
from __future__ import annotations

import re
import time

import psycopg
import pytest
from aiuti_etichette import entra
from ambiente import crea_account
from area_g9_aspetto_scatti import CAMPI
from playwright.sync_api import expect
from prova_admin_shield import PAGINA, admin, esegui, incidente  # noqa: F401 - sono fixture
from strumenti import vino
from strumenti_moduli import larghezza_in_piu

pytestmark = pytest.mark.area("g10_shield")
RUOLO, RIESAME = "admin", "/admin/shield/wine"
APPROVA = "Approva e fissa le due versioni per questo lotto"
NON_PRONTO, SBAGLIATO = "Il secondo fattore non è configurato", "Codice sbagliato, scaduto o già usato."


@pytest.fixture
def etichetta(nav, db, vino_completo):
    riga = vino(db, vino_completo)
    db.execute("UPDATE qr_items SET status='attiva' WHERE id=%s", (riga["qr_item_id"],))
    # Voluto: l'anteprima e' in un riquadro chiuso che non esegue gli script della pagina.
    nav.ammetti("Blocked script execution in 'about:srcdoc'")
    return riga


def esamina(page, riga):
    page.goto(PAGINA)
    page.locator("input[name=slug]").fill(riga["slug"])
    page.get_by_role("button", name="Esamina").click()
    expect(page.get_by_role("heading", name="Verifica entrambe le lingue prima di approvare")).to_be_visible()


def approvate(db, riga):
    return db.execute("SELECT count(*) AS n FROM shield_wine_labels WHERE qr=%s", (riga["qr_item_id"],)).fetchone()["n"]


def in_attesa(db, quante):
    limite = time.monotonic() + 15
    while db.execute("SELECT count(*) AS n FROM pg_stat_activity WHERE cardinality(pg_blocking_pids(pid))>0").fetchone()["n"] < quante:
        assert time.monotonic() < limite, f"non ci sono {quante} richieste ferme"
        time.sleep(0.05)


def prova_g10_due_approvazioni_insieme(nav, dsn, db, admin, etichetta):  # noqa: F811
    nav.ammetti("409")
    entra(nav, admin)
    pagine = [nav.page, nav.page.context.new_page()]
    for page in pagine:
        esamina(page, etichetta)
    # Il registro raggruppa gli eventi uguali per quarto d'ora: le due approvazioni devono caderci dentro insieme.
    if (resta := 900 - time.time() % 900) < 20:
        time.sleep(resta + 1)
    with nav.controllo(RIESAME, APPROVA, "di due approvazioni insieme se ne salva una e l'altra lo dice", RUOLO):
        with psycopg.connect(dsn) as blocco:
            blocco.execute("SELECT 1 FROM wineries WHERE id=%s FOR UPDATE", (etichetta["winery_id"],))
            for ferme, page in enumerate(pagine, 1):
                page.get_by_label("Codice del secondo fattore").fill(admin["codice_otp"]())
                page.get_by_role("button", name=APPROVA).click(no_wait_after=True)
                in_attesa(db, ferme)
            blocco.rollback()
        for page in pagine:
            expect(page.get_by_role("heading", name="QRFACILE Shield").or_(
                page.get_by_role("heading", name="Operazione non completata"))).to_be_visible(timeout=15_000)
        (rifiutata,) = [p for p in pagine if p.get_by_role("heading", name="Operazione non completata").count()]
        expect(rifiutata.get_by_text("hai già approvato questa etichetta da un’altra pagina")).to_be_visible()
        assert larghezza_in_piu(nav, rifiutata) == 0
        assert approvate(db, etichetta) == 1
        assert [r["repeats"] for r in db.execute("SELECT repeats FROM shield_events WHERE qr=%s AND reason='WINE_APPROVED'",
                                                 (etichetta["qr_item_id"],)).fetchall()] == [1]


def prova_g10_campo_del_codice(nav, db, admin, etichetta):  # noqa: F811
    page = nav.page
    nav.ammetti("403")
    entra(nav, admin)
    esamina(page, etichetta)
    campo, pulsante = page.get_by_label("Codice del secondo fattore"), page.get_by_role("button", name=APPROVA)
    expect(page.locator("main").get_by_text("Codice del secondo fattore", exact=True)).to_be_visible()
    assert page.locator('main form:has(input[name="otp"])').evaluate(CAMPI) == {"senza_titolo": [], "attaccati": 0}
    sopra, sotto = campo.bounding_box(), pulsante.bounding_box()
    assert sotto["y"] - sopra["y"] - sopra["height"] >= 8 or sotto["x"] - sopra["x"] - sopra["width"] >= 8, (sopra, sotto)
    assert larghezza_in_piu(nav, page) == 0
    with nav.controllo(RIESAME, APPROVA, "con un codice sbagliato lo dice e non approva", RUOLO):
        campo.fill("abcdef")
        pulsante.click()
        expect(page.get_by_text(SBAGLIATO)).to_be_visible()
        expect(page.get_by_text(NON_PRONTO)).to_have_count(0)
        assert approvate(db, etichetta) == 0


def prova_g10_secondo_fattore_non_configurato(nav, db, etichetta, incidente):  # noqa: F811
    page, numero = nav.page, incidente()
    nav.ammetti("403")
    entra(nav, crea_account(db, "admin"))  # nessuna chiave per questo amministratore

    def spiegato():
        expect(page.get_by_role("heading", name="Accesso non consentito")).to_be_visible()
        expect(page.get_by_text(NON_PRONTO)).to_be_visible()
        expect(page.get_by_text(SBAGLIATO)).to_have_count(0)
        assert larghezza_in_piu(nav, page) == 0

    page.goto(PAGINA)
    with nav.controllo(PAGINA, "Esegui", "senza secondo fattore configurato lo dice e l'incidente resta aperto", RUOLO):
        esegui(page, numero, "close", "123456")
        spiegato()
        assert db.execute("SELECT closed_at FROM shield_events WHERE id=%s", (numero,)).fetchone()["closed_at"] is None
    esamina(page, etichetta)
    with nav.controllo(RIESAME, APPROVA, "senza secondo fattore configurato lo dice e non approva", RUOLO):
        page.get_by_label("Codice del secondo fattore").fill("123456")
        page.get_by_role("button", name=APPROVA).click()
        spiegato()
        assert approvate(db, etichetta) == 0


def prova_g10_incassi_reali_e_di_prova(nav, db, admin, cantina):  # noqa: F811
    page = nav.page
    for ambiente, centesimi in (("live", 1100), ("sandbox", 2200), ("manual", 3300), ("unknown", 4400)):
        db.execute("""INSERT INTO orders (user_id, billing_winery_id, pack, amount_cents, status, paid_at, created_at, payment_environment)
                      VALUES (%s,%s,'start',%s,'paid',1,1,%s)""", (cantina["id"], cantina["cantina_id"], centesimi, ambiente))
    somme = {r["a"]: f"{r['n'] / 100:.2f}€".replace(".", ",") for r in db.execute(
        "SELECT payment_environment AS a, sum(amount_cents) AS n FROM orders WHERE status='paid' GROUP BY 1").fetchall()}
    assert len(set(somme.values())) == 4, somme
    entra(nav, admin)
    page.goto("/admin")
    titolo = page.get_by_text("Incassi reali verificati", exact=True)
    expect(titolo).to_be_visible()
    testo = re.sub(r"\s+", " ", titolo.locator("xpath=..").inner_text())
    for frase in (f"Incassi reali verificati {somme['live']}", f"Pagamenti di prova, non sono soldi veri: {somme['sandbox']}",
                  f"Registrati a mano: {somme['manual']}", f"Vecchi ordini, non si sa se reali o di prova: {somme['unknown']}"):
        assert frase in testo, testo
    assert not re.search(r"\b(?:live|sandbox|kpi)\b", page.locator("main").inner_text(), re.I)
    assert larghezza_in_piu(nav, page) == 0
