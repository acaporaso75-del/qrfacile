"""Area ruoli: registrazione dello studio, inviti, assegnazione, permessi e revoca."""
from __future__ import annotations

import os
import re
import secrets

import pytest
from ambiente import BASE, VINO
from playwright.sync_api import expect
from strumenti import leggi_file, scarica, vino

pytestmark = pytest.mark.area("ruoli")


def collegamento(db, cantina, studio):
    return db.execute(
        "SELECT * FROM studio_clients WHERE winery_id=%s AND studio_user_id=%s", (cantina["cantina_id"], studio["id"])
    ).fetchone()


def link_invito(testo, tipo):
    trovati = re.findall(r"https?://\S+", testo)
    assert len(trovati) == 1 and trovati[0].startswith(f"{BASE}/app/invite/{tipo}/accept/"), trovati
    return trovati[0]


def invito_diretto(dsn, cantina, studio, permessi):
    """Invito creato con la funzione dell'app, senza passare dal pulsante.

    Serve a provare l'accettazione anche quando il pulsante di invito e' rotto:
    il pulsante ha le sue prove, qui sotto.
    """
    os.environ["DATABASE_URL"] = dsn
    from qrfacile_app.services.invitations import create_invitation

    invito = create_invitation(
        invite_type="studio", inviter={"id": cantina["id"], "role": "winery"}, recipient_email=studio["email"],
        winery_id=cantina["cantina_id"], permissions=permessi)
    return invito["id"], f"{BASE}/app/invite/studio/accept/{invito['raw_token']}"


@pytest.fixture
def collegati(db, cantina, nuovo_studio):
    """Cantina con uno studio gia' collegato, con permesso di vedere e modificare."""
    studio = nuovo_studio()
    db.execute(
        """INSERT INTO studio_clients (studio_user_id, winery_id, can_view, can_edit, can_create, created_at)
           VALUES (%s,%s,TRUE,TRUE,FALSE,1)""", (studio["id"], cantina["cantina_id"]))
    return studio


@pytest.fixture
def etichetta(db, cantina, collegati, vino_completo):
    """Etichetta fronte assegnata allo studio collegato."""
    qr = vino(db, vino_completo)["qr_item_id"]
    numero = db.execute(
        """INSERT INTO wine_labels (wine_id, winery_id, qr_item_id, label_type, created_at, updated_at)
           VALUES (%s,%s,%s,'front',1,1) RETURNING id""", (vino_completo, cantina["cantina_id"], qr)).fetchone()["id"]
    db.execute(
        """INSERT INTO label_collaborators (wine_label_id, collaborator_user_id, role, can_view, can_edit, can_media, can_export)
           VALUES (%s,%s,'studio',TRUE,TRUE,TRUE,TRUE)""", (numero, collegati["id"]))
    return numero


def prova_registrazione_studio(nav, db, posta):
    page, codice, parola = nav.page, secrets.token_hex(5), secrets.token_urlsafe(16)
    email = f"nuovo-studio-{codice}@example.test"
    with nav.controllo("/register-studio", "Crea account Studio", "con tutti i campi e le due caselle spuntate l'account viene creato", "visitatore"):
        page.goto("/register-studio")
        for nome, valore in (
            ("Email di accesso", email), ("Password", parola), ("Conferma password", parola),
            ("Ragione sociale", f"Studio Nuovo {codice}"), ("Partita IVA", "12345678903"), ("Codice SDI", "ABC1234"),
            ("Nome del referente", "Ada Prova"), ("Telefono del referente", "+39 333 0000000"),
        ):
            page.get_by_label(nome, exact=True).fill(valore)
        for casella in ("terms_accepted", "privacy_acknowledged"):
            page.locator(f"input[name={casella}]").check()
            expect(page.locator(f"input[name={casella}]")).to_be_checked()
        page.get_by_role("button", name="Crea account Studio").click()
        page.wait_for_url(re.compile(r"\?(created|err)="))
        avviso = page.locator(".note-err")
        assert "created=1" in page.url, f"rifiutata: {avviso.first.inner_text() if avviso.count() else page.url}"
    with nav.controllo("/register-studio", "Crea account Studio", "utente, studio, accettazioni ed email di verifica", "visitatore"):
        riga = db.execute("SELECT u.id, u.role, u.email_verified, s.company_name FROM users u JOIN studios s ON s.user_id=u.id WHERE u.email=%s", (email,)).fetchone()
        assert (riga["role"], riga["email_verified"], riga["company_name"]) == ("studio", 0, f"Studio Nuovo {codice}")
        assert db.execute("SELECT count(*) AS n FROM legal_acceptances WHERE user_id=%s", (riga["id"],)).fetchone()["n"] == 2
        verifica = re.search(r"https?://\S+", posta.attendi(email)[0].get_content()).group(0)
    with nav.controllo("/studio", "primo accesso", "dopo la verifica lo studio apre la sua area", "studio"):
        page.goto(verifica)
        expect(page.get_by_text("Email verificata", exact=True)).to_be_visible()
        nav.entra(email, parola)
        page.wait_for_url(re.compile("/app/start"))
        page.goto("/studio")
        expect(page.get_by_text("Nessuna cantina collegata.")).to_be_visible()


def prova_cantina_invita_dalle_impostazioni(nav, db, posta, cantina, nuovo_studio):
    page, studio = nav.page, nuovo_studio()
    nav.entra(cantina["email"], cantina["parola"])
    page.wait_for_url(re.compile("/app/dashboard"))
    page.goto("/app/winery/settings")
    with nav.controllo("/app/winery/settings", "Invita studio", "email allo studio con il collegamento e conferma a schermo"):
        page.get_by_label("Email studio", exact=True).fill(studio["email"])
        page.get_by_label("Permessi iniziali", exact=True).select_option("graphic")
        with page.expect_response(re.compile("/app/settings/studios/invite$")) as attesa:
            page.get_by_role("button", name="Invita studio", exact=True).click()
        assert attesa.value.status == 303, f"risposta {attesa.value.status} invece dell'invito"
        expect(page.get_by_text("Invito inviato allo studio")).to_be_visible()
        link_invito(posta.attendi(studio["email"])[0].get_content(), "studio")
        assert db.execute("SELECT status FROM invites WHERE invitee_email=%s", (studio["email"],)).fetchone()["status"] == "pending"


def prova_cantina_invita_dal_centro_inviti(nav, db, cantina, nuovo_studio):
    page, studio = nav.page, nuovo_studio()
    nav.entra(cantina["email"], cantina["parola"])
    page.wait_for_url(re.compile("/app/dashboard"))
    page.goto("/app/invitations")
    with nav.controllo("/app/invitations", "Crea invito", "invito salvato e collegamento mostrato una volta"):
        page.get_by_label("Email del destinatario").fill(studio["email"])
        with page.expect_response(lambda r: r.request.method == "POST") as attesa:
            page.get_by_role("button", name="Crea invito").click()
        assert attesa.value.status == 200, f"risposta {attesa.value.status} invece dell'invito"
        link_invito(page.get_by_label("Link di invito").input_value(), "studio")
        assert db.execute("SELECT status FROM invites WHERE invitee_email=%s", (studio["email"],)).fetchone()["status"] == "pending"


def prova_nuovo_lotto_rimanda_agli_inviti(nav, db, cantina):
    page = nav.page
    db.execute("INSERT INTO wines_master (winery_id, name, created_at, updated_at) VALUES (%s,%s,1,1)", (cantina["cantina_id"], VINO))
    nav.entra(cantina["email"], cantina["parola"])
    page.wait_for_url(re.compile("/app/dashboard"))
    page.goto("/app/new-wine")
    with nav.controllo("/app/new-wine", "impostazioni della cantina", "nessun invito promesso qui: si apre la pagina che lo spedisce davvero"):
        expect(page.locator("input[name=invite_studio_email]")).to_have_count(0)
        page.get_by_role("link", name="impostazioni della cantina").click()
        expect(page).to_have_url(re.compile("/app/winery/settings"))
        expect(page.locator("#invite-studio")).to_be_visible()


def prova_invito_dalla_nuova_etichetta_si_consegna(nav, db, posta, cantina, nuovo_studio, bozza):
    page, studio = nav.page, nuovo_studio()
    nav.entra(cantina["email"], cantina["parola"])
    page.wait_for_url(re.compile("/app/dashboard"))
    page.goto(f"/app/new-label?wine_id={bozza}")
    with nav.controllo("/app/new-label", "Crea etichetta", "con «Invita nuovo Studio» l'invito resta in attesa, come dice la pagina"):
        page.locator("details.newWineStudioDetails > summary").click()
        page.locator("input[name=studio_work_mode][value=invite]").check()
        page.get_by_label("Email Studio Grafico").fill(studio["email"])
        page.get_by_role("button", name="Crea etichetta", exact=True).click()
        expect(page).to_have_url(re.compile(r"/app/label/\d+$"))
        assert db.execute("SELECT status FROM invites WHERE invitee_email=%s", (studio["email"],)).fetchone()["status"] == "pending"
    with nav.controllo("/app/invitations", "Reinvia", "dal Centro inviti lo studio riceve il collegamento"):
        page.goto("/app/invitations")
        page.get_by_role("button", name="Reinvia").click()
        expect(page.locator("main .h1")).to_have_text("Nuovo link di invito")
        testo = posta.attendi(studio["email"])[0].get_content()
        assert re.search(r"/app/invite/(studio|label|wine)/accept/", testo), testo


def prova_reinvio_consegna_il_nuovo_collegamento(nav, dsn, posta, cantina, nuovo_studio):
    page, studio = nav.page, nuovo_studio()
    _, vecchio = invito_diretto(dsn, cantina, studio, {"can_view": True})
    nav.entra(cantina["email"], cantina["parola"])
    page.wait_for_url(re.compile("/app/dashboard"))
    page.goto("/app/invitations")
    with nav.controllo("/app/invitations", "Reinvia", "il nuovo collegamento arriva per email e a schermo, il vecchio non vale più"):
        page.get_by_role("button", name="Reinvia").click()
        nuovo = link_invito(posta.attendi(studio["email"])[0].get_content(), "studio")
        assert nuovo != vecchio
        expect(page.get_by_label("Link di invito")).to_have_value(nuovo)
        nav.ammetti("410")
        altro = nav.altro_accesso(studio)
        assert altro.goto(vecchio).status == 410
        altro.goto(nuovo)
        expect(altro.get_by_role("button", name="Accetta invito")).to_be_visible()


def prova_studio_accetta_l_invito(nav, dsn, db, cantina, nuovo_studio):
    page, studio, estraneo = nav.page, nuovo_studio(), nuovo_studio()
    _, link = invito_diretto(dsn, cantina, studio, {"can_view": True, "can_edit": True})
    with nav.controllo("/app/invite/studio/accept/…", "invito aperto da un altro studio", "non può accettarlo", "studio"):
        altro = nav.altro_accesso(estraneo)
        altro.goto(link)
        expect(altro.get_by_text("Questo invito è destinato a un altro indirizzo email.")).to_be_visible()
        expect(altro.get_by_role("button", name="Accetta invito")).to_have_count(0)
    with nav.controllo("/app/invite/…/accept/…", "Accedi per accettare", "login e ritorno all'invito", "studio"):
        page.goto(link)
        expect(page.get_by_text(cantina["nome"])).to_be_visible()
        page.get_by_role("link", name="Accedi per accettare").click()
        page.get_by_label("Email", exact=True).fill(studio["email"])
        page.get_by_label("Password", exact=True).fill(studio["parola"])
        page.get_by_role("button", name="Entra", exact=True).click()
        expect(page).to_have_url(re.compile("/app/invite/resume"))
    with nav.controllo("/app/invite/resume", "Accetta invito", "collegamento salvato con i permessi scelti", "studio"):
        page.get_by_role("button", name="Accetta invito").click()
        expect(page.get_by_text("Invito accettato correttamente")).to_be_visible()
        riga = collegamento(db, cantina, studio)
        assert (riga["can_view"], riga["can_edit"], riga["can_create"]) == (True, True, False)
        assert collegamento(db, cantina, estraneo) is None
    with nav.controllo("/studio", "Apri cantina", "lo studio vede la cantina e nessuna etichetta non assegnata", "studio"):
        page.goto("/studio")
        expect(page.get_by_text(cantina["nome"])).to_be_visible()
        page.get_by_role("link", name="Apri cantina").click()
        expect(page.get_by_text("Nessuna etichetta assegnata. Per lavorarci chiedi alla cantina di assegnartene una.")).to_be_visible()
    with nav.controllo("/app/invite/studio/accept/…", "collegamento già usato", "dice che l'invito è già accettato", "studio"):
        page.goto(link)
        expect(page.get_by_text("Invito già accettato")).to_be_visible()


def prova_cantina_revoca_un_invito_in_attesa(nav, dsn, db, cantina, nuovo_studio):
    page, studio = nav.page, nuovo_studio()
    numero, link = invito_diretto(dsn, cantina, studio, {"can_view": True})
    nav.entra(cantina["email"], cantina["parola"])
    page.wait_for_url(re.compile("/app/dashboard"))
    page.goto("/app/invitations")
    with nav.controllo("/app/invitations", "Revoca", "invito revocato e collegamento non più valido"):
        page.get_by_role("button", name="Revoca", exact=True).click()
        expect(page.get_by_text("Invito revocato")).to_be_visible()
        assert db.execute("SELECT status FROM invites WHERE id=%s", (numero,)).fetchone()["status"] == "revoked"
        nav.ammetti("410")
        altro = nav.altro_accesso(studio)
        assert altro.goto(link).status == 410
        expect(altro.get_by_text("Questo invito è stato revocato")).to_be_visible()


def prova_studio_invita_la_cantina(nav, db, posta, cantina, nuovo_studio):
    page, studio = nav.page, nuovo_studio()
    nav.entra(studio["email"], studio["parola"])
    page.wait_for_url(re.compile("/app/start"))
    page.goto("/studio")
    with nav.controllo("/studio", "Invita una cantina", "email alla cantina con il collegamento", "studio"):
        page.get_by_label("Email della cantina da invitare").fill(cantina["email"])
        page.get_by_role("button", name="Invita una cantina").click()
        expect(page.get_by_text("Invito creato ed email inviata alla cantina")).to_be_visible()
        link = link_invito(posta.attendi(cantina["email"])[0].get_content(), "winery")
    with nav.controllo("/app/invite/…/accept/…", "Accetta invito", "cantina e studio collegati"):
        altra = nav.altro_accesso(cantina)
        altra.goto(link)
        altra.get_by_role("button", name="Accetta invito").click()
        expect(altra.get_by_text("Invito accettato correttamente")).to_be_visible()
        riga = collegamento(db, cantina, studio)
        assert riga and riga["can_view"] and riga["can_edit"]


def prova_assegnazione_e_lavoro_dello_studio(nav, db, cantina, collegati, nuovo_studio, vino_completo):
    page, studio, estraneo = nav.page, collegati, nuovo_studio()
    lavoro = nav.altro_accesso(studio)
    nav.ammetti("403")
    with nav.controllo("/app/wine/…", "vino non assegnato", "lo studio collegato non lo apre", "studio"):
        assert lavoro.goto(f"/app/wine/{vino_completo}").status == 403

    with nav.controllo("/app/new-label", "Crea etichetta", "etichetta creata e assegnata allo studio scelto"):
        nav.entra(cantina["email"], cantina["parola"])
        page.wait_for_url(re.compile("/app/dashboard"))
        page.goto(f"/app/wine/{vino_completo}")
        page.locator("#altre-opzioni > summary").click()
        page.get_by_role("link", name="+ Etichetta").click()
        page.locator("details.newWineStudioDetails > summary").click()
        page.locator("input[name=studio_work_mode][value=connected]").check()
        page.get_by_label("Studio collegato").select_option(label=studio["nome"])
        page.get_by_role("button", name="Crea etichetta", exact=True).click()
        expect(page).to_have_url(re.compile(r"/app/label/\d+$"))
        etichetta = int(page.url.rsplit("/", 1)[1])
        expect(page.locator("main").get_by_text(studio["nome"])).to_be_visible()
        assegnati = db.execute("SELECT * FROM label_collaborators WHERE wine_label_id=%s AND active", (etichetta,)).fetchall()
        assert [(a["collaborator_user_id"], a["can_view"], a["can_edit"], a["can_publish"]) for a in assegnati] == [(studio["id"], True, True, False)]

    with nav.controllo("/studio/winery/…", "Apri etichetta", "lo studio vede e apre solo l'etichetta assegnata", "studio"):
        lavoro.goto(f"/studio/winery/{cantina['cantina_id']}")
        expect(lavoro.get_by_text(VINO)).to_be_visible()
        lavoro.get_by_role("link", name="Apri etichetta", exact=True).click()
        expect(lavoro).to_have_url(re.compile(f"/app/label/{etichetta}$"))
        expect(lavoro.get_by_role("link", name="Studio o collaboratore")).to_have_count(0)

    with nav.controllo("/app/wine/…/compliance", "Aggiungi allergene", "lo studio modifica i dati del vino assegnato", "studio"):
        lavoro.goto(f"/app/wine/{vino_completo}/compliance")
        lavoro.get_by_role("textbox", name="Aggiungi allergene").fill("Latte")
        lavoro.get_by_role("button", name="Aggiungi allergene").click()
        expect(lavoro.locator(".complianceChip", has_text="Latte")).to_be_visible()
        assert db.execute("SELECT count(*) AS n FROM wine_allergens WHERE wine_id=%s", (vino_completo,)).fetchone()["n"] == 2

    with nav.controllo("/app/wine/…/review", "pubblicazione", "lo studio non ha il pulsante e il server rifiuta", "studio"):
        lavoro.goto(f"/app/wine/{vino_completo}/review")
        expect(lavoro.get_by_text("Solo la cantina proprietaria può pubblicare.").first).to_be_visible()
        expect(lavoro.get_by_role("button", name="Pubblica etichetta")).to_have_count(0)
        stato = lavoro.evaluate("u => fetch(u, {method: 'POST'}).then(r => r.status)", f"/app/wine/{vino_completo}/publish")
        assert stato == 403 and vino(db, vino_completo)["status"] == "bozza"

    with nav.controllo("/studio/winery/…", "Export QR", "lo studio scarica il QR giusto", "studio"):
        lavoro.goto(f"/studio/winery/{cantina['cantina_id']}")
        lavoro.get_by_role("link", name="Export QR").click()
        nome, dati = scarica(lavoro, lavoro.get_by_role("link", name="Scarica PDF per la tipografia"))
        assert leggi_file(nav, nome, dati) == f"{BASE}/e/{vino(db, vino_completo)['slug']}"

    with nav.controllo("/app/wine/…", "studio estraneo", "un altro studio non vede vino, etichetta, cantina", "studio"):
        fuori = nav.altro_accesso(estraneo)
        for indirizzo in (f"/app/wine/{vino_completo}", f"/app/label/{etichetta}", f"/app/wine/{vino_completo}/compliance", f"/app/wine/{vino_completo}/export"):
            assert fuori.goto(indirizzo).status == 403, indirizzo
        fuori.goto("/studio")
        expect(fuori.get_by_text(cantina["nome"])).to_have_count(0)


def prova_assegnazione_dalla_scheda_vino(nav, db, cantina, collegati, etichetta, vino_completo):
    page = nav.page
    db.execute("UPDATE label_collaborators SET active=FALSE WHERE wine_label_id=%s", (etichetta,))
    nav.entra(cantina["email"], cantina["parola"])
    page.wait_for_url(re.compile("/app/dashboard"))
    page.goto(f"/app/wine/{vino_completo}")
    with nav.controllo("/app/wine/…", "Salva", "Gestione grafica: studio assegnato al lotto"):
        page.locator("#altre-opzioni > summary").click()
        page.get_by_label("Gestione grafica").select_option(f"studio:{collegati['id']}")
        page.get_by_role("button", name="Salva", exact=True).click()
        expect(page.get_by_text(f"Studio o collaboratore assegnato: {collegati['nome']}")).to_be_visible()
    # L'assegnazione dalla scheda vino non dà il permesso di scaricare: chi può darlo lo decide la cantina.
    lavoro = nav.altro_accesso(collegati)
    with nav.controllo("/studio/winery/…", "Export QR", "senza permesso il pulsante non c'è e la pagina dice a chi chiederlo", "studio"):
        for indirizzo in (f"/studio/winery/{cantina['cantina_id']}", "/app/dashboard", f"/app/wine/{vino_completo}"):
            lavoro.goto(indirizzo)
            expect(lavoro.get_by_text("Per scaricare il QR chiedi il permesso alla cantina.").first).to_be_visible()
            assert lavoro.locator('main a[href*="export"]').count() == 0, indirizzo
    db.execute("UPDATE label_collaborators SET can_export=TRUE WHERE wine_label_id=%s AND active", (etichetta,))
    with nav.controllo("/studio/winery/…", "Export QR", "il pulsante offerto allo studio funziona", "studio"):
        lavoro.goto(f"/studio/winery/{cantina['cantina_id']}")
        with lavoro.expect_navigation() as attesa:
            lavoro.get_by_role("link", name="Export QR").click()
        nav.ammetti("403")
        assert attesa.value.status == 200, f"risposta {attesa.value.status} per il pulsante Export QR"
        expect(lavoro.get_by_role("link", name="Scarica PDF per la tipografia")).to_be_visible()


def prova_gestisce_la_cantina_non_assegna_lo_studio(nav, db, cantina, collegati, bozza):
    page = nav.page
    nav.entra(cantina["email"], cantina["parola"])
    page.wait_for_url(re.compile("/app/dashboard"))
    page.goto(f"/app/new-label?wine_id={bozza}")
    with nav.controllo("/app/new-label", "Crea etichetta", "con «La cantina gestisce direttamente il lavoro» lo studio non viene assegnato"):
        page.locator("details.newWineStudioDetails > summary").click()
        page.locator("input[name=studio_work_mode][value=self]").check()
        page.get_by_role("button", name="Crea etichetta", exact=True).click()
        expect(page).to_have_url(re.compile(r"/app/label/\d+$"))
        numero = int(page.url.rsplit("/", 1)[1])
        assegnati = db.execute("SELECT count(*) AS n FROM label_collaborators WHERE wine_label_id=%s AND active", (numero,)).fetchone()["n"]
        assert assegnati == 0, "lo studio collegato è stato assegnato lo stesso"


def prova_permesso_di_sola_vista(nav, db, cantina, collegati, etichetta, vino_completo):
    page = nav.page
    nav.entra(cantina["email"], cantina["parola"])
    page.wait_for_url(re.compile("/app/dashboard"))
    page.goto("/app/winery/settings")
    with nav.controllo("/app/winery/settings", "Salva permessi", "Solo vista: permessi ridotti anche sull'etichetta"):
        page.get_by_label("Gestisci permessi").select_option("view")
        page.get_by_role("button", name="Salva permessi").click()
        expect(page.get_by_text("Permessi aggiornati e sincronizzati sulle etichette")).to_be_visible()
        assert collegamento(db, cantina, collegati)["can_edit"] is False
        riga = db.execute("SELECT can_view, can_edit, can_media FROM label_collaborators WHERE wine_label_id=%s AND active", (etichetta,)).fetchone()
        assert (riga["can_view"], riga["can_edit"], riga["can_media"]) == (True, False, False)
    with nav.controllo("/app/wine/…/compliance", "Aggiungi allergene", "lo studio vede ma non modifica", "studio"):
        nav.ammetti("403")
        lavoro = nav.altro_accesso(collegati)
        assert lavoro.goto(f"/app/wine/{vino_completo}/compliance").status == 200
        campo = lavoro.get_by_role("textbox", name="Aggiungi allergene")
        if campo.count():
            campo.fill("Latte")
            lavoro.get_by_role("button", name="Aggiungi allergene").click()
            expect(lavoro.get_by_text("Accesso non consentito")).to_be_visible()
        assert db.execute("SELECT count(*) AS n FROM wine_allergens WHERE wine_id=%s", (vino_completo,)).fetchone()["n"] == 1


def prova_storico_e_stato_pubblico(nav, db, cantina, collegati, etichetta):
    db.execute("""CREATE TABLE IF NOT EXISTS wine_label_history (
        id BIGSERIAL PRIMARY KEY, wine_label_id BIGINT NOT NULL, actor_user_id BIGINT, action TEXT,
        snapshot JSONB NOT NULL, created_at BIGINT NOT NULL)""")
    db.execute(
        """INSERT INTO wine_label_history (wine_label_id, actor_user_id, action, snapshot, created_at)
           VALUES (%s,%s,'prova','{"title_override":"Titolo storico","public_enabled":true}',1)""", (etichetta, cantina["id"]))

    def ripristina(page):
        db.execute("UPDATE wine_labels SET title_override='Titolo nuovo', public_enabled=FALSE WHERE id=%s", (etichetta,))
        page.goto(f"/app/label/{etichetta}")
        page.get_by_role("link", name="Storico", exact=True).click()
        page.get_by_role("button", name="Rollback", exact=True).click()
        expect(page.get_by_text("Rollback eseguito")).to_be_visible()
        riga = db.execute("SELECT title_override, public_enabled FROM wine_labels WHERE id=%s", (etichetta,)).fetchone()
        return riga["title_override"], riga["public_enabled"]

    with nav.controllo("/app/label/…/history", "Rollback", "allo studio torna il titolo, lo stato pubblico resta com'è", "studio"):
        assert ripristina(nav.altro_accesso(collegati)) == ("Titolo storico", False)
    with nav.controllo("/app/label/…/history", "Rollback", "alla cantina tornano titolo e stato pubblico"):
        nav.entra(cantina["email"], cantina["parola"])
        nav.page.wait_for_url(re.compile("/app/dashboard"))
        assert ripristina(nav.page) == ("Titolo storico", True)


def prova_file_di_stampa_e_permesso_di_scaricare(nav, db, cantina, collegati, etichetta):
    lavoro = nav.altro_accesso(collegati)
    nav.entra(cantina["email"], cantina["parola"])
    nav.page.wait_for_url(re.compile("/app/dashboard"))
    indirizzi = {"/app/labels/printpack.pdf": "application/pdf", f"/app/labels/export-zip?ids={etichetta}": "application/zip"}
    for permesso in (True, False):
        db.execute("UPDATE label_collaborators SET can_export=%s WHERE wine_label_id=%s AND active", (permesso, etichetta))
        for indirizzo, tipo in indirizzi.items():
            with nav.controllo(indirizzo.split("?")[0], "file aperto dall'indirizzo", f"permesso di scaricare {'dato' if permesso else 'tolto'}", "studio"):
                risposta = lavoro.request.get(f"{BASE}{indirizzo}")
                assert risposta.status == (200 if permesso else 404), indirizzo
                assert (risposta.headers["content-type"] == tipo) is permesso, indirizzo
            with nav.controllo(indirizzo.split("?")[0], "file aperto dall'indirizzo", "la cantina scarica sempre"):
                risposta = nav.page.request.get(f"{BASE}{indirizzo}")
                assert (risposta.status, risposta.headers["content-type"]) == (200, tipo), indirizzo


def prova_revoca_dell_accesso(nav, db, cantina, collegati, etichetta, vino_completo):
    page = nav.page
    lavoro = nav.altro_accesso(collegati)
    assert lavoro.goto(f"/app/label/{etichetta}").status == 200
    nav.entra(cantina["email"], cantina["parola"])
    page.wait_for_url(re.compile("/app/dashboard"))
    page.goto("/app/winery/settings")
    with nav.controllo("/app/winery/settings", "Revoca accesso", "chiede conferma e toglie collegamento e assegnazioni"):
        page.get_by_role("button", name="Revoca accesso").click()
        expect(page.get_by_text("Accesso revocato su cantina ed etichette")).to_be_visible()
        assert [f[0] for f in nav.finestre] == ["confirm"]
        assert collegamento(db, cantina, collegati) is None
        assert db.execute("SELECT count(*) AS n FROM label_collaborators WHERE wine_label_id=%s AND active", (etichetta,)).fetchone()["n"] == 0
    with nav.controllo("/app/wine/…", "studio revocato", "con la sessione ancora aperta non vede più nulla", "studio"):
        nav.ammetti("403")
        for indirizzo in (f"/app/label/{etichetta}", f"/app/wine/{vino_completo}", f"/app/wine/{vino_completo}/compliance", f"/app/wine/{vino_completo}/export"):
            assert lavoro.goto(indirizzo).status == 403, indirizzo
        lavoro.goto("/studio")
        expect(lavoro.get_by_text("Nessuna cantina collegata.")).to_be_visible()
