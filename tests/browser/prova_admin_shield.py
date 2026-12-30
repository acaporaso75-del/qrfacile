"""Area admin_shield: pannello Shield acceso, filtri, azioni con secondo fattore, approvazione delle etichette."""
from __future__ import annotations

import hashlib
import json
import re
import time
import uuid

import pytest
from ambiente import SITO_FINTO, VINO, crea_account
from area_admin_shield import CARTELLA_OTP, COLLEGAMENTO_MARTA
from passi_admin_studio import arrivato, entra, nome, segui
from passlib.totp import TOTP
from playwright.sync_api import expect
from strumenti import vino

pytestmark = pytest.mark.area("admin_shield")
PAGINA = "/admin/shield"


@pytest.fixture
def admin(db):
    """Amministratore con il suo secondo fattore: ogni codice vale una volta sola."""
    account, totp, usati = crea_account(db, "admin"), TOTP.new(), []
    chiave = CARTELLA_OTP / f"{account['id']}.key"
    chiave.write_text(totp.base32_key, encoding="ascii")
    chiave.chmod(0o600)

    def codice():
        # L'app accetta il codice in corso, il precedente e il successivo, e mai uno gia' superato. Si parte da quello
        # in corso, poi il successivo: cosi' ognuno vale ancora se nel frattempo scattano i 30 secondi.
        adesso = time.time()
        usati.append(max([int(adesso) // 30, *(n + 1 for n in usati)]))
        assert usati[-1] <= int(adesso) // 30 + 1, "troppi codici in pochi secondi: l'app non accetterebbe ancora questo"
        gettone = totp.generate(usati[-1] * 30).token
        for istante in (adesso, adesso + 30):
            totp.match(gettone, time=istante, window=30)  # si ferma qui se il codice non fosse valido o stesse per scadere
        return gettone
    return {**account, "codice_otp": codice}


@pytest.fixture
def incidente(db):
    def crea(tipo="PROVA", gravita="P2", giorni=0, tenant=0, qr=None):
        numero = uuid.uuid4()
        db.execute("""INSERT INTO shield_events (id, ts, tenant, qr, kind, severity, reason, action, dedup)
                      VALUES (%s, now()-%s*interval '1 day', %s, %s, %s, %s, 'MOTIVO', 'HELD', %s)""",
                   (numero, giorni, tenant, qr, f"SHIELD_{tipo}", gravita, str(numero)))
        return str(numero)
    return crea


def incidenti(page):
    return page.locator("section.card", has=page.get_by_role("heading", name="Incidenti", exact=True))


def esegui(page, evento, azione, codice, **campi):
    modulo = page.locator('form[action="/admin/shield/action"]')
    modulo.locator("[name=event]").fill(evento)
    modulo.locator("[name=action]").select_option(azione)
    modulo.locator("[name=otp]").fill(codice)
    for nome, valore in campi.items():
        modulo.locator(f"[name={nome}]").fill(valore)
    modulo.get_by_role("button", name="Esegui").click()


def prova_link_del_pannello(nav, admin):
    page = nav.page
    entra(nav, admin)
    for pagina, elemento, arrivo in (("/admin", "QRFACILE Shield", "shield"), (PAGINA, "Admin", "admin"), (PAGINA, "Segnalazioni", "segnalazioni")):
        with nav.controllo(pagina, elemento, f"apre la pagina giusta: {nome(arrivo)}", "admin"):
            assert arrivato(segui(nav.page, pagina, elemento, ".topbar-actions"), arrivo)
    # La lista di lavoro e' un altro programma: qui risponde una pagina finta.
    page.context.route(re.compile(re.escape(COLLEGAMENTO_MARTA)), lambda r: r.fulfill(
        content_type="text/html", body="<!doctype html><title>Lista finta</title><link rel=icon href='data:,'><h1>Lista finta</h1>"))
    with nav.controllo(PAGINA, "Worklist Marta", "va all'indirizzo configurato", "admin"):
        assert arrivato(segui(page, PAGINA, "Worklist Marta"), (COLLEGAMENTO_MARTA, "Lista finta", "Lista finta"))


def prova_filtri_ed_esportazione(nav, db, admin, incidente):
    page, segno = nav.page, f"TIPO{admin['id']}"
    oggi, grave, vecchio = incidente(segno, "P3"), incidente(segno, "P1"), incidente(segno, "P1", giorni=4)
    entra(nav, admin)
    page.goto(PAGINA)

    def filtra(giorni, testo, gravita):
        page.locator("select[name=days]").select_option(giorni)
        page.locator("input[name=q]").fill(testo)
        page.locator("input[name=severity]").fill(gravita)
        page.get_by_role("button", name="Filtra").click()

    for giorni, testo, gravita, visti in (("1", segno.lower(), "", {oggi, grave}), ("7", segno, "", {oggi, grave, vecchio}),
                                          ("7", segno, "P1", {grave, vecchio}), ("30", vecchio, "", {vecchio}), ("1", "nessuno", "", set())):
        with nav.controllo(PAGINA, "Filtra", f"giorni {giorni}, testo e gravità «{gravita or 'tutte'}»: {len(visti)} incidenti", "admin"):
            filtra(giorni, testo, gravita)
            expect(page.locator("select[name=days]")).to_have_value(giorni)
            for numero in (oggi, grave, vecchio):
                expect(incidenti(page).get_by_text(numero)).to_have_count(int(numero in visti))
    with nav.controllo(PAGINA, "Esporta conteggi", "gli stessi conteggi del database, senza dati personali", "admin"):
        page.goto(f"{PAGINA}?days=7")
        page.get_by_role("link", name="Esporta conteggi").click()
        expect(page).to_have_url(re.compile(r"days=7&export=true$"))
        dati = json.loads(page.locator("pre").first.inner_text())
        attesi = db.execute("""SELECT count(*) AS n FROM shield_events WHERE closed_at IS NULL AND severity!='P4'
                               AND ts>=(date_trunc('day',now() AT TIME ZONE 'Europe/Rome')-interval '6 days') AT TIME ZONE 'Europe/Rome'""").fetchone()["n"]
        assert (dati["days"], dati["mode"], dati["counts"]["aperti"]) == (7, "ENFORCE", attesi)
        assert all(isinstance(v, (int, type(None))) for v in dati["counts"].values())


def prova_chiudere_un_incidente(nav, db, admin, incidente):
    page, numero = nav.page, incidente()

    def chiuso():
        r = db.execute("SELECT closed_at, closed_by FROM shield_events WHERE id=%s", (numero,)).fetchone()
        return bool(r["closed_at"]), r["closed_by"]

    entra(nav, admin)
    nav.ammetti("403")
    page.goto(PAGINA)
    with nav.controllo(PAGINA, "Esegui", "senza codice o con un codice sbagliato l'incidente resta aperto", "admin"):
        page.get_by_role("button", name="Esegui").click()
        assert page.locator('form[action="/admin/shield/action"] [name=event]').evaluate("e => e.validity.valueMissing")
        esegui(page, numero, "close", "abcdef")
        expect(page.get_by_role("heading", level=1)).to_be_visible()
        assert chiuso() == (False, None)
    codice = admin["codice_otp"]()
    with nav.controllo(PAGINA, "Esegui", "Chiudi: incidente chiuso da questo amministratore e azione registrata", "admin"):
        page.goto(PAGINA)
        esegui(page, numero, "close", codice)
        expect(incidenti(page).locator("p", has_text=numero)).to_contain_text("chiuso")
        assert chiuso() == (True, admin["id"])
        # Il modulo ha un campo di nome "action": la spia dei clic deve annotare comunque l'indirizzo vero.
        assert nav.clic[-1]["destinazione"] == "POST /admin/shield/action"
        assert db.execute("SELECT 1 FROM shield_events WHERE reason='ADMIN_CLOSE' AND actor=%s", (admin["id"],)).fetchone()
    with nav.controllo(PAGINA, "Esegui", "lo stesso codice non vale due volte", "admin"):
        altro = incidente()
        esegui(page, altro, "close", codice)
        expect(page.get_by_role("heading", name="Accesso non consentito")).to_be_visible()
        assert db.execute("SELECT closed_at FROM shield_events WHERE id=%s", (altro,)).fetchone()["closed_at"] is None


def prova_riprova_consegna(nav, db, admin, incidente):
    page, numero = nav.page, incidente()
    db.execute("INSERT INTO shield_outbox (event_id, attempts, dead) VALUES (%s,6,true)", (numero,))
    entra(nav, admin)
    page.goto(PAGINA)
    with nav.controllo(PAGINA, "Esegui", "Riprova consegna: l'avviso torna in coda da capo", "admin"):
        esegui(page, numero, "retry", admin["codice_otp"]())
        expect(incidenti(page).get_by_text(numero)).to_be_visible()
        riga = db.execute("SELECT dead, attempts, sent FROM shield_outbox WHERE event_id=%s", (numero,)).fetchone()
        assert (riga["dead"], riga["attempts"], riga["sent"]) == (False, 0, None)


def prova_autorizza_e_blocca_un_indirizzo(nav, db, admin, incidente):
    page, azienda = nav.page, crea_account(db, "business")
    indirizzo = f"{SITO_FINTO}/shield-{azienda['id']}"
    impronta, slug = hashlib.sha256(indirizzo.encode()).hexdigest(), f"SCUD{azienda['id']:05d}"
    qr = db.execute(
        """INSERT INTO qr_items (owner_user_id, qr_type, module, status, slug, title, public_path, payload, created_at, updated_at)
           VALUES (%s,'external','link','attiva',%s,'Listino',%s,jsonb_build_object('type','link','url',%s::text,'content',
                   jsonb_build_object('link',jsonb_build_object('url',%s::text))),1,1) RETURNING id""",
        (azienda["id"], slug, f"/d/{slug}", indirizzo, indirizzo)).fetchone()["id"]
    db.execute("INSERT INTO shield_checks (tenant, qr, digest, state, reason, operation) VALUES (%s,%s,%s,'UNKNOWN','PROVA','EDIT')", (azienda["id"], qr, impronta))
    numero = incidente(tenant=azienda["id"], qr=qr)

    def regole():
        return {r["decision"]: r["actor"] for r in db.execute("SELECT decision, actor FROM shield_rules WHERE tenant=%s AND digest=%s", (azienda["id"], impronta))}

    entra(nav, admin)
    page.goto(PAGINA)
    with nav.controllo(PAGINA, "Esegui", "Autorizza URL: regola salvata e valida 24 ore", "admin"):
        esegui(page, numero, "allow", admin["codice_otp"](), target=indirizzo)
        expect(incidenti(page).get_by_text(numero)).to_be_visible()
        assert regole() == {"VERIFIED": admin["id"]}
        assert db.execute("SELECT expires BETWEEN now()+interval '23 hours' AND now()+interval '25 hours' AS ok FROM shield_rules WHERE digest=%s", (impronta,)).fetchone()["ok"]
    fuori = nav.nuovo_contesto().new_page()
    with nav.controllo(PAGINA, "Esegui", "Blocca URL: il QR già pubblicato smette di aprirlo", "admin"):
        fuori.goto(f"/d/{slug}")
        expect(fuori.get_by_role("heading", level=1)).to_have_text(f"Listino /shield-{azienda['id']}")
        esegui(page, numero, "block", admin["codice_otp"](), target=indirizzo)
        expect(incidenti(page).get_by_text(numero)).to_be_visible()
        assert set(regole()) == {"VERIFIED", "BLOCKED"}
        assert db.execute("SELECT status FROM qr_items WHERE id=%s", (qr,)).fetchone()["status"] == "sospesa"
        nav.ammetti("404")
        assert fuori.goto(f"/d/{slug}").status == 404


def prova_approvazione_di_una_etichetta(nav, db, admin, vino_completo):
    page = nav.page
    riga = vino(db, vino_completo)
    db.execute("UPDATE qr_items SET status='attiva' WHERE id=%s", (riga["qr_item_id"],))

    def approvate():
        return db.execute("SELECT actor FROM shield_wine_labels WHERE qr=%s", (riga["qr_item_id"],)).fetchall()

    def esamina(slug):
        page.goto(PAGINA)
        page.locator("input[name=slug]").fill(slug)
        page.get_by_role("button", name="Esamina").click()

    entra(nav, admin)
    # Voluto: l'anteprima e' in un riquadro chiuso che non esegue gli script della pagina.
    nav.ammetti("Blocked script execution in 'about:srcdoc'")
    with nav.controllo(PAGINA, "Esamina", "codice inesistente: pagina di errore e nessuna approvazione", "admin"):
        nav.ammetti("404")
        esamina("codice-che-non-esiste")
        expect(page.get_by_role("heading", name="Pagina non trovata")).to_be_visible()
        assert approvate() == []
    with nav.controllo(PAGINA, "Esamina", "mostra le due lingue della stessa etichetta senza approvarla", "admin"):
        esamina(riga["slug"])
        expect(page.get_by_role("heading", name="Verifica entrambe le lingue prima di approvare")).to_be_visible()
        for lingua in ("it", "en"):
            expect(page.frame_locator(f'iframe[title="{lingua}"]').locator("body")).to_contain_text(VINO)
        assert approvate() == []
    approva = page.get_by_role("button", name="Approva e fissa le due versioni per questo lotto")
    with nav.controllo("/admin/shield/wine", "Approva e fissa le due versioni per questo lotto", "con un codice sbagliato non approva", "admin"):
        nav.ammetti("403")
        page.locator("input[name=otp]").fill("abcdef")
        approva.click()
        expect(page.get_by_role("heading", name="Accesso non consentito")).to_be_visible()
        assert approvate() == []
    with nav.controllo("/admin/shield/wine", "Approva e fissa le due versioni per questo lotto", "chi scansiona vede la versione approvata anche se i dati cambiano", "admin"):
        esamina(riga["slug"])
        page.locator("input[name=otp]").fill(admin["codice_otp"]())
        approva.click()
        expect(page).to_have_url(re.compile("/admin/shield$"))
        assert [a["actor"] for a in approvate()] == [admin["id"]]
        db.execute("UPDATE qr_wines SET wine_name='Nome cambiato dopo' WHERE id=%s", (vino_completo,))
        fuori = nav.nuovo_contesto().new_page()
        fuori.goto(f"/e/{riga['slug']}")
        expect(fuori.locator("body")).to_contain_text(VINO)
        expect(fuori.locator("body")).not_to_contain_text("Nome cambiato dopo")
    with nav.controllo("/admin/shield/wine", "Shield", "torna al pannello", "admin"):
        esamina(riga["slug"])
        page.locator(".topbar-actions").get_by_role("link", name="Shield", exact=True).click()
        expect(page).to_have_url(re.compile("/admin/shield$"))
        expect(page.get_by_role("heading", name="QRFACILE Shield")).to_be_visible()


def prova_shield_chiuso_alla_cantina(nav, cantina):
    nav.ammetti("403")
    entra(nav, cantina)
    with nav.controllo(PAGINA, "apertura della pagina", "la cantina non entra"):
        assert nav.page.goto(PAGINA).status == 403
        expect(nav.page.get_by_role("heading", name="Accesso non consentito")).to_be_visible()
