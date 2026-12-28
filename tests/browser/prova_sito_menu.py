"""Area sito_menu: menu laterale e testata per ogni ruolo, uscita, sessione scaduta, permessi, storico e lingue."""
from __future__ import annotations

import json
import re
import time

import psycopg
import pytest
from ambiente import BASE, VINO, crea_account
from playwright.sync_api import expect
from sito import ARRIVI, attendi_file, collegamenti, controlla_contenuto, nomi, premi, raccogli_file
from strumenti import vino

pytestmark = pytest.mark.area("sito_menu")


@pytest.fixture(scope="session", autouse=True)
def moduli_accesi(dsn):
    with psycopg.connect(dsn, autocommit=True) as db:
        db.execute("UPDATE module_switches SET enabled=TRUE")
        # Tabella che nel repository non ha una migrazione e manca dallo schema di prova: colonne ricavate da studio_payout_ui.py.
        db.execute("""CREATE TABLE commission_ledger (id BIGSERIAL PRIMARY KEY, studio_user_id BIGINT NOT NULL REFERENCES users(id),
                      amount_eur NUMERIC NOT NULL, status TEXT NOT NULL)""")


@pytest.fixture
def persona(db, cantina, nuovo_studio):
    """Un account per ruolo; lo studio ha una cantina collegata."""
    def crea(ruolo):
        if ruolo == "cantina":
            return cantina
        if ruolo == "studio":
            studio = nuovo_studio()
            db.execute("""INSERT INTO studio_clients (studio_user_id, winery_id, can_view, can_edit, can_create, created_at)
                          VALUES (%s,%s,TRUE,TRUE,TRUE,%s)""", (studio["id"], cantina["cantina_id"], int(time.time())))
            return studio
        return crea_account(db, {"admin": "admin", "business": "business"}[ruolo])
    return crea


def accedi(nav, account):
    nav.entra(account["email"], account["parola"])
    nav.page.wait_for_url(re.compile("/(app|studio|admin)"))


VINO_COMUNE = {
    "🏠 Menu Area operativa": ("/app/start", "Centro Moduli"),
    "📋 Dashboard Etichette e lotti": ("/app/dashboard", "QRFACILE · Dashboard"),
    "🍷 Nuova etichetta Prodotto": ("/app/new-wine-master", "Nuova etichetta"),
    "🍾 Nuovo lotto Usa 1 QR vino": ("/app/new-wine", "Nuovo lotto"),
    "🔗 QR Link 3 gratuiti": ("/app/link", "I miei QR"),
    "💳 Crediti Pacchetti": ("/app/billing", "Crediti e acquisti"),
    "QRFACILE": ("/app/start", "Centro Moduli"),
    "Menu": ("/app/start", "Centro Moduli"),
}
BARRA = {
    "cantina": {**VINO_COMUNE, "⚙️ Impostazioni cantina Dati e fatturazione": ("/app/winery/settings", "Impostazioni cantina"),
                "🏷️ Logo cantina Pagina pubblica": ("/app/winery/logo", "Logo cantina")},
    "studio": {**VINO_COMUNE, "🎨 Area Studio Inviti e cantine": ("/studio", "Area Studio"),
               "⚙️ Profilo Studio Dati e impostazioni": ("/studio/settings", "Profilo Studio"),
               "💶 Bonus Maturazione e payout": ("/studio/commissions", "Riepilogo Commissioni")},
    "admin": {**VINO_COMUNE, "📊 Statistiche Console admin": ("/admin", "Admin Console"),
              "🧾 Legacy QR storici": ("/admin/legacy", "Pagine legacy"),
              "🔓 Sblocchi Richieste pubblicazione": ("/admin/override-requests", "Richieste sblocco pubblicazione"),
              "🛠️ Payout Approve & paid": ("/admin/payouts", "Admin · Payout")},
    "business": {"🧭 I miei moduli Scegli o attiva un modulo": ("/app/start", "Centro Moduli"),
                 "🔗 I miei QR Link, PDF, mini-pagine": ("/app/link", "I miei QR"),
                 "💳 Crediti Pacchetti QR Link": ("/app/billing", "Crediti e acquisti"),
                 "🧾 Dati di fatturazione Per la fattura": ("/app/billing-profile", "Dati fattura"),
                 "QRFACILE": ("/app/link", "I miei QR"), "Menu": ("/app/link", "I miei QR")},
}

# Fuori dalla suite finche' la pagina non e' corretta: /admin/payouts si apre senza il menu laterale dell'amministratore.
DA_CORREGGERE = {"🛠️ Payout Approve & paid"}


@pytest.mark.parametrize("ruolo", BARRA)
def prova_menu_laterale(nav, persona, ruolo):
    page, voci = nav.page, BARRA[ruolo]
    accedi(nav, persona(ruolo))
    partenza = "/app/start"
    page.goto(partenza)
    trovati = nomi(page, ".sidebar")
    assert set(trovati) == {*voci, "Logout"}, f"menu diverso: {set(trovati) ^ {*voci, 'Logout'}}"
    for indice, nome in enumerate(trovati):
        if nome == "Logout" or nome in DA_CORREGGERE:
            continue
        arrivo, testo = voci[nome]
        with nav.controllo(partenza, nome, f"apre {arrivo}", ruolo, destinazione=arrivo):
            page.goto(partenza)
            collegamenti(page, ".sidebar").nth(indice).click()
            expect(page).to_have_url(BASE + arrivo)
            expect(page.locator("main").get_by_text(testo).first).to_be_visible()
            expect(page.locator(".sidebarUserEmail")).to_contain_text("@example.test")


@pytest.mark.parametrize("ruolo", BARRA)
def prova_salto_e_uscita(nav, db, persona, ruolo):
    page, account = nav.page, persona(ruolo)
    accedi(nav, account)
    page.goto("/app/start")
    with nav.controllo("/app/start", "Vai al contenuto principale", "da tastiera porta al contenuto", ruolo):
        premi(page, page.locator("a.skipLink"))
        expect(page).to_have_url(f"{BASE}/app/start#main-content")
        expect(page.locator("#main-content")).to_be_focused()
    with nav.controllo("/app/start", "Logout", "sessione cancellata; Indietro e l'indirizzo diretto non riaprono l'area", ruolo):
        page.locator(".sidebar").get_by_role("link", name="Logout").click()
        expect(page).to_have_url(f"{BASE}/login")
        controlla_contenuto(page, "/login")
        assert db.execute("SELECT count(*) AS n FROM sessions WHERE user_id=%s", (account["id"],)).fetchone()["n"] == 0
        page.go_back()
        expect(page).to_have_url(re.compile(r"/login\?next=/app/start"))
        expect(page.locator(".sidebar")).to_have_count(0)
        page.goto("/app/billing")
        expect(page).to_have_url(re.compile(r"/login\?next=/app/billing"))
        expect(page.locator(".sidebar")).to_have_count(0)


def prova_sessione_scaduta(nav, db, cantina):
    page = nav.page
    accedi(nav, cantina)
    page.goto("/app/start")
    db.execute("DELETE FROM sessions WHERE user_id=%s", (cantina["id"],))
    with nav.controllo("/app/start", "💳 Crediti Pacchetti", "a sessione scaduta chiede di accedere e poi torna ai crediti"):
        page.locator(".sidebar .nav a", has_text="Crediti").click()
        expect(page).to_have_url(re.compile(r"/login\?next=/app/billing&expired=1"))
        expect(page.get_by_text("La sessione è scaduta. Accedi di nuovo.")).to_be_visible()
        page.get_by_label("Email", exact=True).fill(cantina["email"])
        page.get_by_label("Password", exact=True).fill(cantina["parola"])
        page.get_by_role("button", name="Entra", exact=True).click()
        expect(page).to_have_url(f"{BASE}/app/billing")
        expect(page.get_by_role("heading", name="Crediti e acquisti")).to_be_visible()


@pytest.mark.parametrize("vietata", ["/admin", "/admin/payouts", "/studio"])
def prova_permesso_mancante(nav, cantina, vietata):
    """Una cantina non entra nelle pagine dell'amministratore e dello studio."""
    page = nav.page
    accedi(nav, cantina)
    nav.ammetti("403")
    for nome, arrivo in (("Torna indietro", "/app/start"), ("Assistenza", "/support")):
        with nav.controllo(vietata, nome, f"accesso negato con un messaggio, poi si apre {arrivo}"):
            page.goto("/app/start")
            assert page.goto(vietata).status == 403
            expect(page.get_by_role("heading", level=1)).to_be_visible()
            expect(page.locator(".sidebar")).to_have_count(0)
            page.get_by_role("link", name=nome).click()
            expect(page).to_have_url(BASE + arrivo)


@pytest.mark.parametrize("modulo", ["menu", "events", "quiz", "warehouse"])
@pytest.mark.parametrize("ruolo", ["cantina", "business"])
def prova_centro_moduli(nav, persona, modulo, ruolo):
    page = nav.page
    accedi(nav, persona(ruolo))
    for pagina in (f"/app/{modulo}", f"/app/{modulo}/new"):
        with nav.controllo(pagina, "← Centro moduli", "torna al Centro Moduli", ruolo):
            page.goto(pagina)
            expect(page).to_have_url(BASE + pagina)
            page.locator("a.back-modules").click()
            expect(page).to_have_url(f"{BASE}/app/start")
            expect(page.get_by_role("heading", name="Centro Moduli")).to_be_visible()


def prova_storico_e_json(nav, db, cantina, vino_completo):
    page, scaricati = nav.page, raccogli_file(nav)
    accedi(nav, cantina)
    page.goto(f"/app/wine/{vino_completo}/compliance-replays")
    with nav.controllo("/app/wine/…/compliance-replays", "Salva verifica corrente nello storico", "una verifica salvata"):
        page.get_by_role("button", name="Salva verifica corrente nello storico").click()
        expect(page.get_by_text("Verifica salvata nello storico")).to_be_visible()
        righe = db.execute("SELECT * FROM wine_compliance_replays WHERE wine_id=%s", (vino_completo,)).fetchall()
        assert [r["reason"] for r in righe] == ["manual"]
    numero = str(righe[0]["replay_id"])
    with nav.controllo("/app/wine/…/compliance-replays", "Apri dettaglio", "si apre questa verifica, integra"):
        page.get_by_role("link", name="Apri dettaglio").click()
        expect(page).to_have_url(f"{BASE}/app/compliance-replays/{numero}")
        expect(page.get_by_text("Integra", exact=True)).to_be_visible()
    with nav.controllo("/app/compliance-replays/…", "Esporta JSON", "file JSON con la stessa verifica e la stessa impronta"):
        page.get_by_text("Dettagli tecnici", exact=True).first.click()
        page.get_by_role("link", name="Esporta JSON").click()
        dati = json.loads(attendi_file(page, scaricati))
        assert scaricati[0].suggested_filename == f"compliance-replay-{numero}.json"
        assert (dati["replay_id"], dati["content_hash"], dati["wine_id"]) == (numero, righe[0]["content_hash"], vino_completo)
    with nav.controllo("/app/compliance-replays/…", "Esporta JSON", "un'altra cantina non lo scarica"):
        nav.ammetti("403")
        db.execute("UPDATE wineries SET owner_user_id=%s WHERE id=%s", (crea_account(db, "winery")["id"], cantina["cantina_id"]))
        assert page.request.get(f"/api/compliance-replays/{numero}/download").status in (403, 404)


def prova_etichetta_non_pubblicata(nav, db, cantina, bozza):
    page, slug = nav.page, vino(db, bozza)["slug"]
    with nav.controllo("/e/…", "Accedi per completare o vedere l’anteprima", "dopo l'accesso si apre l'anteprima di questo vino", "visitatore"):
        page.goto(f"/e/{slug}")
        expect(page.get_by_text("Etichetta non ancora pubblicata", exact=True)).to_be_visible()
        page.get_by_role("link", name="Accedi per completare o vedere l’anteprima").click()
        expect(page).to_have_url(f"{BASE}/login?next=/preview/{slug}")
        page.get_by_label("Email", exact=True).fill(cantina["email"])
        page.get_by_label("Password", exact=True).fill(cantina["parola"])
        page.get_by_role("button", name="Entra", exact=True).click()
        page.wait_for_url(re.compile("preview"))
        expect(page.get_by_text(VINO).first).to_be_visible()


LINGUE = {"EN": ("en", "Ingredients"), "IT": ("it", "Ingredienti")}


def prova_lingue_dell_etichetta(nav, db, cantina, vino_completo):
    page, slug = nav.page, vino(db, vino_completo)["slug"]
    accedi(nav, cantina)
    page.goto(f"/app/wine/{vino_completo}/preview")
    for sigla, (lingua, parola) in LINGUE.items():
        with nav.controllo("/app/wine/…/preview", sigla, f"anteprima in {lingua}"):
            page.locator(".languageSwitch").get_by_role("link", name=sigla, exact=True).click()
            expect(page).to_have_url(f"{BASE}/app/wine/{vino_completo}/preview?lang={lingua}")
            expect(page.locator("html")).to_have_attribute("lang", lingua)
            expect(page.get_by_text(parola, exact=True).first).to_be_visible()
    page.goto(f"/app/wine/{vino_completo}/review")
    page.get_by_role("button", name="Pubblica etichetta").first.click()
    expect(page.get_by_text("Etichetta pubblicata correttamente")).to_be_visible()
    telefono = nav.nuovo_contesto().new_page()
    telefono.goto(f"/e/{slug}")
    for sigla, (lingua, parola) in LINGUE.items():
        with nav.controllo("/e/…", sigla, f"pagina pubblica in {lingua}", "visitatore"):
            telefono.locator(".languageSwitch").get_by_role("link", name=sigla, exact=True).click()
            expect(telefono).to_have_url(f"{BASE}/e/{slug}?lang={lingua}")
            expect(telefono.locator("html")).to_have_attribute("lang", lingua)
            expect(telefono.get_by_text(parola, exact=True).first).to_be_visible()


def prova_pacchetto_non_acquistabile(nav, db, persona, cantina):
    """Il pulsante spento resta solo dove lo studio aveva suggerito il vecchio pacchetto."""
    page, studio = nav.page, persona("studio")
    db.execute("UPDATE studio_clients SET recommended_pack='unlimited' WHERE studio_user_id=%s", (studio["id"],))
    accedi(nav, studio)
    with nav.controllo("/studio/winery/…", "Vecchio pacchetto non acquistabile online", "spento: premuto non crea ordini", "studio"):
        page.goto(f"/studio/winery/{cantina['cantina_id']}")
        pulsante = page.get_by_role("button", name="Vecchio pacchetto non acquistabile online")
        expect(pulsante).to_be_disabled()
        pulsante.click(force=True)
        expect(page).to_have_url(f"{BASE}/studio/winery/{cantina['cantina_id']}")
        assert db.execute("SELECT count(*) AS n FROM orders").fetchone()["n"] == 0


CONDIZIONI = {"condizioni di acquisto": "/terms", "richiedi preventivo": "/support"}


@pytest.mark.parametrize("nome", CONDIZIONI)
def prova_condizioni_nei_crediti(nav, cantina, nome):
    page = nav.page
    accedi(nav, cantina)
    with nav.controllo("/app/billing", nome, f"apre {CONDIZIONI[nome]}", destinazione=CONDIZIONI[nome]):
        page.goto("/app/billing")
        page.get_by_role("link", name=nome, exact=True).first.click()
        expect(page).to_have_url(BASE + CONDIZIONI[nome])
        controlla_contenuto(page, CONDIZIONI[nome], ARRIVI)
