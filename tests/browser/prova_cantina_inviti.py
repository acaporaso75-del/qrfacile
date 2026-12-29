"""Cantina e studio: inviti dalle impostazioni, accettazione, rifiuto, salti nella pagina e file dell'etichetta."""
from __future__ import annotations

import io
import os
import re
import secrets

import pytest
from aiuti_cantina import chiudi_sessioni, sessione_scaduta
from aiuti_etichette import Errori, collega, collegamento_a, entra, prepara, segui, testo_pagina  # noqa: F401 - prepara e' una fixture
from ambiente import BASE, crea_account
from biglietti_comuni import doppio_invio
from PIL import Image
from playwright.sync_api import expect
from prova_etichette import carica_immagine
from prova_primo_qr import figura
from prova_ruoli import collegamento, invito_diretto

pytestmark = pytest.mark.area("cantina_inviti")
IMPOSTAZIONI = "/app/winery/settings"
RIPRENDI = "/app/invite/resume"


def invito(db, numero):
    return db.execute("SELECT * FROM invites WHERE id=%s", (numero,)).fetchone()


def in_attesa(db, email):
    return db.execute("SELECT count(*) AS n FROM invites WHERE invitee_email=%s AND status='pending'", (email,)).fetchone()["n"]


def scheda_dell_invito(page, email):
    return page.locator("article.wineryInvitePending", has_text=email)


@pytest.fixture
def invitato(nav, dsn, cantina, nuovo_studio):
    """Invito a uno studio, creato con la funzione dell'app: i pulsanti di creazione hanno le loro prove."""
    studio = nuovo_studio()
    numero, link = invito_diretto(dsn, cantina, studio, {"can_view": True, "can_edit": True})
    return {**studio, "numero": numero, "link": link}


# ------------------------------------------------------------------ inviti in attesa nelle impostazioni


def prova_reinvia_dalle_impostazioni(nav, db, posta, cantina, invitato):
    page, email = nav.page, invitato["email"]
    entra(nav, cantina)
    page.goto(IMPOSTAZIONI)
    vecchia = nav.contesto.new_page()
    vecchia.goto(IMPOSTAZIONI)
    with nav.controllo(IMPOSTAZIONI, "Reinvia", "lo studio riceve un collegamento nuovo e resta un solo invito in attesa"):
        scheda_dell_invito(page, email).get_by_role("button", name="Reinvia", exact=True).click()
        expect(page.locator("main .h1")).to_have_text("Nuovo link di invito")
        nuovo = page.get_by_label("Link di invito").input_value()
        assert nuovo != invitato["link"] and nuovo in posta.attendi(email)[0].get_content()
        assert invito(db, invitato["numero"])["status"] == "revoked" and in_attesa(db, email) == 1
    for codice in ("409", "410", "429"):
        nav.ammetti(codice)
    ospite = nav.nuovo_contesto().new_page()
    with nav.controllo("/app/invite/studio/accept/…", "collegamento vecchio e nuovo", "il vecchio non vale più, il nuovo apre l'invito", "visitatore"):
        ospite.goto(invitato["link"])
        expect(testo_pagina(ospite)).to_contain_text("Questo invito è stato revocato")
        ospite.goto(nuovo)
        expect(testo_pagina(ospite)).to_contain_text("Sei stato invitato")
    with nav.controllo(IMPOSTAZIONI, "Reinvia", "da una scheda rimasta indietro: spiega che è già stato reinviato e non manda altre email"):
        scheda_dell_invito(vecchia, email).get_by_role("button", name="Reinvia", exact=True).click()
        expect(testo_pagina(vecchia)).to_contain_text("Questo invito non è più in attesa")
        assert len(posta.per(email)) == 1 and in_attesa(db, email) == 1
    page.goto(IMPOSTAZIONI)
    with nav.controllo(IMPOSTAZIONI, "Reinvia", "subito dopo: chiede di aspettare, il collegamento già inviato resta valido"):
        scheda_dell_invito(page, email).get_by_role("button", name="Reinvia", exact=True).click()
        expect(testo_pagina(page)).to_contain_text("attendi un minuto prima di reinviarla")
        assert len(posta.per(email)) == 1 and in_attesa(db, email) == 1


def prova_revoca_dalle_impostazioni(nav, db, posta, cantina, invitato):
    page, email = nav.page, invitato["email"]
    entra(nav, cantina)
    page.goto(IMPOSTAZIONI)
    vecchia = nav.contesto.new_page()
    vecchia.goto(IMPOSTAZIONI)
    with nav.controllo(IMPOSTAZIONI, "Revoca", "invito annullato, conferma a schermo e collegamento non più valido"):
        scheda_dell_invito(page, email).get_by_role("button", name="Revoca", exact=True).click()
        expect(page).to_have_url(re.compile("/app/invitations"))
        expect(page.get_by_text("Invito revocato")).to_be_visible()
        assert invito(db, invitato["numero"])["status"] == "revoked" and in_attesa(db, email) == 0
        assert nav.contesto.request.get(invitato["link"]).status == 410
    with nav.controllo(IMPOSTAZIONI, "inviti in attesa", "l'invito revocato non compare più nelle impostazioni"):
        page.goto(IMPOSTAZIONI)
        expect(page.get_by_role("heading", name="Impostazioni cantina")).to_be_visible()
        expect(page.locator("article.wineryInvitePending")).to_have_count(0)
    nav.ammetti("409")
    with nav.controllo(IMPOSTAZIONI, "Revoca", "da una scheda rimasta indietro: spiega che l'invito non è più in attesa"):
        scheda_dell_invito(vecchia, email).get_by_role("button", name="Revoca", exact=True).click()
        expect(testo_pagina(vecchia)).to_contain_text("Questo invito non è più in attesa")
        assert posta.per(email) == []


@pytest.mark.parametrize("pulsante,azione,in_attesa_dopo,messaggi", [("Reinvia", "resend", 1, 1), ("Revoca", "revoke", 0, 0)],
                         ids=["reinvia", "revoca"])
def prova_doppio_clic_dalle_impostazioni(nav, db, posta, cantina, invitato, pulsante, azione, in_attesa_dopo, messaggi):
    page, email = nav.page, invitato["email"]
    entra(nav, cantina)
    page.goto(IMPOSTAZIONI)
    nav.ammetti("409")
    with nav.controllo(IMPOSTAZIONI, pulsante, "doppio clic con la rete lenta: vale una volta sola e la pagina dice com'è andata"):
        doppio_invio(page, scheda_dell_invito(page, email).get_by_role("button", name=pulsante, exact=True),
                     f"/app/invitations/{invitato['numero']}/{azione}")
        expect(testo_pagina(page)).to_contain_text(re.compile("Invito revocato|Nuovo link di invito|Questo invito non è più in attesa"))
        assert invito(db, invitato["numero"])["status"] == "revoked"
        assert in_attesa(db, email) == in_attesa_dopo and len(posta.per(email)) == messaggi


@pytest.mark.parametrize("pulsante", ["Reinvia", "Revoca"])
def prova_invito_con_sessione_scaduta(nav, db, posta, cantina, invitato, pulsante):
    page = nav.page
    entra(nav, cantina)
    page.goto(IMPOSTAZIONI)
    with nav.controllo(IMPOSTAZIONI, pulsante, "sessione scaduta: chiede di entrare e l'invito resta com'era"):
        chiudi_sessioni(db, cantina)
        scheda_dell_invito(page, invitato["email"]).get_by_role("button", name=pulsante, exact=True).click()
        expect(page).to_have_url(re.compile("/login"))
        sessione_scaduta(page)
        assert invito(db, invitato["numero"])["status"] == "pending" and posta.per(invitato["email"]) == []


def prova_impostazioni_chiuse_agli_altri(nav, invitato):
    page = nav.page
    entra(nav, invitato)
    nav.ammetti("403")
    with nav.controllo(IMPOSTAZIONI, "permesso mancante", "lo studio non apre le impostazioni della cantina", "studio"):
        assert page.goto(IMPOSTAZIONI).status == 403
        expect(page.get_by_role("heading", name="Accesso non consentito")).to_be_visible()
        expect(testo_pagina(page)).not_to_contain_text("Profilo fiscale")


# ------------------------------------------------------------------ salti nella pagina delle impostazioni


def in_vista_e_scoperto(page, sezione):
    """Il titolo della sezione e' sullo schermo e non resta nascosto sotto la barra in alto."""
    titolo = page.locator(f"{sezione} .h2").first
    expect(titolo).to_be_in_viewport()
    page.wait_for_function("""e => { const r = e.getBoundingClientRect();
        const sopra = document.elementFromPoint(r.left + 8, r.top + r.height / 2);
        return sopra && (e === sopra || e.contains(sopra)); }""", arg=titolo.element_handle())


@pytest.mark.parametrize("collegato", [False, True], ids=["senza-studi", "con-uno-studio"])
def prova_salti_delle_impostazioni(nav, db, cantina, nuovo_studio, collegato):
    page = nav.page
    if collegato:
        collega(db, cantina, nuovo_studio())
    voci = [("Dati e fatturazione", "#profilo-fiscale"), ("Studi e collaboratori", "#studi-grafici"),
            ("Gestisci collegamenti", "#studios-collegati") if collegato else ("Invita studio", "#invite-studio")]
    entra(nav, cantina)
    with Errori() as errori:
        for nome, sezione in voci:
            with errori.voce(nome), nav.controllo(IMPOSTAZIONI, nome, f"scorre fino a {sezione} e il titolo si legge", destinazione=sezione):
                page.goto(IMPOSTAZIONI)
                collegamento_a(page, nome, sezione).click()
                expect(page).to_have_url(re.compile(re.escape(sezione) + "$"))
                in_vista_e_scoperto(page, sezione)
    with nav.controllo(IMPOSTAZIONI, "tasto Indietro", "dal salto si torna alla stessa pagina senza ricaricarla"):
        page.goto(IMPOSTAZIONI)
        page.get_by_label("Email studio", exact=True).fill("bozza@example.test")
        collegamento_a(page, "Studi e collaboratori", "#studi-grafici").click()
        expect(page).to_have_url(re.compile("#studi-grafici$"))
        page.go_back()
        expect(page).to_have_url(BASE + IMPOSTAZIONI)
        expect(page.get_by_label("Email studio", exact=True)).to_have_value("bozza@example.test")


def prova_salti_dopo_un_errore(nav, db, cantina):
    """Dopo un salvataggio rifiutato si e' su /settings/fiscal: i salti funzionano e non perdono i dati scritti."""
    page = nav.page
    entra(nav, cantina)
    page.goto(IMPOSTAZIONI)
    modulo = page.locator("#profilo-fiscale")
    for nome, valore in (("Ragione sociale", "Cantina di Prova srl"), ("Partita IVA", "12345678901"), ("Codice SDI", "ABC1234"),
                         ("Indirizzo di fatturazione", "Via Vigna 1"), ("Città", "Benevento"), ("CAP", "82100"), ("Provincia", "BN")):
        modulo.get_by_label(nome, exact=True).fill(valore)
    nav.ammetti("422")
    modulo.get_by_role("button", name="Salva profilo fiscale").click()
    expect(page.get_by_text("La partita IVA non è valida: controlla le 11 cifre.")).to_be_visible()
    for nome, sezione in (("Studi e collaboratori", "#studi-grafici"), ("Dati e fatturazione", "#profilo-fiscale"), ("Invita studio", "#invite-studio")):
        with nav.controllo("/app/winery/settings/fiscal", nome, "si resta sulla pagina con l'errore e i dati scritti", destinazione=sezione):
            collegamento_a(page, nome, sezione).click()
            expect(page).to_have_url(re.compile(re.escape(sezione) + "$"))
            in_vista_e_scoperto(page, sezione)
            expect(modulo.get_by_label("Partita IVA", exact=True)).to_have_value("12345678901")
            assert db.execute("SELECT vat FROM wineries WHERE id=%s", (cantina["cantina_id"],)).fetchone()["vat"] is None


# ------------------------------------------------------------------ chi riceve l'invito


def prova_accedi_e_accetta(nav, db, cantina, invitato):
    page = nav.page
    page.goto(invitato["link"])
    expect(testo_pagina(page)).to_contain_text(cantina["nome"])
    with nav.controllo("/app/invite/studio/accept/…", "Accedi per accettare", "password sbagliata: errore, e l'invito non si perde", "visitatore",
                       destinazione="/login?next=/app/invite/resume"):
        page.get_by_role("link", name="Accedi per accettare", exact=True).click()
        expect(page).to_have_url(f"{BASE}/login?next={RIPRENDI}")
        page.get_by_label("Email", exact=True).fill(invitato["email"])
        page.get_by_label("Password", exact=True).fill(secrets.token_urlsafe(16))
        page.get_by_role("button", name="Entra", exact=True).press("Enter")
        expect(page.get_by_role("alert")).to_contain_text("Email o password sbagliate")
        assert invito(db, invitato["numero"])["status"] == "pending"
    page.get_by_label("Email", exact=True).fill(invitato["email"])
    page.get_by_label("Password", exact=True).fill(invitato["parola"])
    page.get_by_role("button", name="Entra", exact=True).click()
    expect(page).to_have_url(BASE + RIPRENDI)
    with nav.controllo(RIPRENDI, "Accetta invito", "studio collegato con i permessi dell'invito, senza pubblicazione", "studio",
                       destinazione="/app/invite/decide"):
        expect(testo_pagina(page)).to_contain_text("Permessi: visualizzazione, modifica")
        page.get_by_role("button", name="Accetta invito", exact=True).click()
        expect(page).to_have_url(re.compile("/app/invitations"))
        expect(page.get_by_text("Invito accettato correttamente")).to_be_visible()
        riga = collegamento(db, cantina, invitato)
        assert (riga["can_view"], riga["can_edit"], riga["can_create"]) == (True, True, False)
        assert invito(db, invitato["numero"])["status"] == "accepted"
    with nav.controllo("/app/invite/studio/accept/…", "collegamento già usato", "dice che l'invito è già accettato", "studio"):
        page.goto(invitato["link"])
        expect(testo_pagina(page)).to_contain_text("Invito già accettato")
        expect(page.get_by_role("button", name="Accetta invito")).to_have_count(0)


@pytest.mark.parametrize("pulsante, risposta, stato, messaggio, collegati", [
    ("Accetta invito", "accept", "accepted", "Invito accettato correttamente", 1), ("Rifiuta", "reject", "rejected", "Invito rifiutato", 0),
], ids=["accetta", "rifiuta"])
def prova_doppio_clic_sulla_risposta(nav, db, cantina, invitato, pulsante, risposta, stato, messaggio, collegati):
    page = nav.page
    entra(nav, invitato)
    page.goto(invitato["link"])
    vecchia = nav.contesto.new_page()
    vecchia.goto(invitato["link"])
    with nav.controllo("/app/invite/studio/accept/…", pulsante, "doppio clic con la rete lenta: stessa conferma e una sola risposta salvata", "studio",
                       destinazione="/app/invite/decide"):
        doppio_invio(page, page.get_by_role("button", name=pulsante, exact=True), "/app/invite/decide")
        expect(page).to_have_url(re.compile("/app/invitations"))
        expect(page.get_by_text(messaggio)).to_be_visible()
        assert invito(db, invitato["numero"])["status"] == stato
        assert (collegamento(db, cantina, invitato) is not None) == bool(collegati)
        righe = db.execute("SELECT action FROM audit_log WHERE entity_type='invite' AND entity_id=%s AND user_id=%s",
                           (invitato["numero"], invitato["id"])).fetchall()
        assert [riga["action"] for riga in righe] == [f"invitation_{stato}"]
        assert db.execute("SELECT count(*) AS n FROM invitation_grants WHERE invitation_id=%s",
                          (invitato["numero"],)).fetchone()["n"] == collegati
    altro = "Rifiuta" if risposta == "accept" else "Accetta invito"
    nav.ammetti("404")
    with nav.controllo("/app/invite/studio/accept/…", altro, "da una scheda rimasta indietro: la risposta già data non cambia", "studio",
                       destinazione="/app/invite/decide"):
        vecchia.get_by_role("button", name=altro, exact=True).click()
        expect(vecchia).to_have_url(re.compile("/app/invite/decide"))
        assert invito(db, invitato["numero"])["status"] == stato
        assert (collegamento(db, cantina, invitato) is not None) == bool(collegati)


@pytest.mark.parametrize("pulsante", ["Accetta invito", "Rifiuta"])
def prova_risposta_quando_non_si_puo(nav, db, cantina, invitato, pulsante):
    page = nav.page
    entra(nav, invitato)
    page.goto(invitato["link"])
    with nav.controllo("/app/invite/studio/accept/…", pulsante, "sessione scaduta: chiede di entrare e non decide nulla", "studio",
                       destinazione="/app/invite/decide"):
        chiudi_sessioni(db, invitato)
        page.get_by_role("button", name=pulsante, exact=True).click()
        expect(page).to_have_url(re.compile("/login"))
        sessione_scaduta(page)
        assert invito(db, invitato["numero"])["status"] == "pending"
    entra(nav, invitato)
    page.goto(invitato["link"])
    nav.ammetti("410")
    with nav.controllo("/app/invite/studio/accept/…", pulsante, "invito scaduto mentre la pagina era aperta: lo dice e non collega", "studio",
                       destinazione="/app/invite/decide"):
        db.execute("UPDATE invites SET created_at=now()-interval '20 days', expires_at=now()-interval '1 day' WHERE id=%s", (invitato["numero"],))
        page.get_by_role("button", name=pulsante, exact=True).click()
        expect(testo_pagina(page)).to_contain_text("Invito scaduto")
        assert collegamento(db, cantina, invitato) is None and invito(db, invitato["numero"])["status"] == "expired"


def prova_invito_di_un_altro(nav, db, cantina, invitato, nuovo_studio):
    page, altro = nav.page, nuovo_studio()
    entra(nav, altro)
    with nav.controllo("/app/invite/studio/accept/…", "account sbagliato", "spiega che l'invito è per un'altra persona e non mostra i pulsanti", "studio"):
        page.goto(invitato["link"])
        expect(testo_pagina(page)).to_contain_text("Questo invito è destinato a un altro indirizzo email.")
        for pulsante in ("Accetta invito", "Rifiuta"):
            expect(page.get_by_role("button", name=pulsante)).to_have_count(0)
        assert collegamento(db, cantina, altro) is None


def _registra_studio(page, email, parola):
    for nome, valore in (("Email di accesso", email), ("Password", parola), ("Conferma password", parola),
                         ("Ragione sociale", "Studio Invitato"), ("Partita IVA", "12345678903"), ("Codice SDI", "ABC1234"),
                         ("Nome del referente", "Ada Prova"), ("Telefono del referente", "+39 333 0000000")):
        page.get_by_label(nome, exact=True).fill(valore)
    return "Crea account Studio"


def _registra_cantina(page, email, parola):
    for nome, valore in (("Email", email), ("Password", parola), ("Conferma password", parola), ("Nome cantina", "Cantina Invitata")):
        page.get_by_label(nome, exact=True).fill(valore)
    return "Crea account Cantina"


@pytest.mark.parametrize("tipo", ["studio", "collaborator", "winery"])
def prova_registrati_e_accetta(nav, dsn, db, posta, cantina, nuovo_studio, tipo):
    """Tutto il percorso di chi non ha ancora un account: registrazione, email, accesso e invito accettato."""
    os.environ["DATABASE_URL"] = dsn
    from qrfacile_app.services.invitations import create_invitation

    page, grafico = nav.page, nuovo_studio()
    email, parola = f"invitata-{tipo}-{grafico['codice']}@example.test", secrets.token_urlsafe(16)
    mittente = {"id": cantina["id"], "role": "winery"} if tipo != "winery" else {"id": grafico["id"], "role": "studio"}
    creato = create_invitation(invite_type=tipo, inviter=mittente, recipient_email=email,
                               winery_id=cantina["cantina_id"] if tipo != "winery" else None, permissions={"can_view": True})
    href = "/register-studio" if tipo != "winery" else "/register-winery"
    page.goto(f"/app/invite/{tipo}/accept/{creato['raw_token']}")
    with nav.controllo(f"/app/invite/{tipo}/accept/…", "Registrati per accettare", f"si apre {href} e l'invito resta ricordato", "visitatore",
                       destinazione=f"{href}?next={RIPRENDI}"):
        page.get_by_role("link", name="Registrati per accettare", exact=True).click()
        expect(page).to_have_url(f"{BASE}{href}?next={RIPRENDI}")
        expect(page.locator(f'form[action="{href}"]')).to_have_count(1)
    crea = (_registra_studio if tipo != "winery" else _registra_cantina)(page, email, parola)
    for casella in ("terms_accepted", "privacy_acknowledged"):
        page.locator(f"input[name={casella}]").check()
    with nav.controllo(href, crea, "account creato: l'accesso ricorda che c'è un invito da aprire", "visitatore"):
        page.get_by_role("button", name=crea, exact=True).click()
        expect(page).to_have_url(re.compile(r"/login\?created=1&next=" + RIPRENDI + "$"))
    verifica = nav.contesto.new_page()
    verifica.goto(re.search(r"https?://\S+", posta.attendi(email)[0].get_content()).group(0))
    expect(verifica.get_by_role("heading", name="Email verificata")).to_be_visible()
    verifica.close()
    page.get_by_label("Email", exact=True).fill(email)
    page.get_by_label("Password", exact=True).fill(parola)
    page.get_by_role("button", name="Entra", exact=True).click()
    expect(page).to_have_url(BASE + RIPRENDI)
    with nav.controllo(RIPRENDI, "Accetta invito", "studio e cantina collegati in sola vista", "studio" if tipo != "winery" else "cantina",
                       destinazione="/app/invite/decide"):
        page.get_by_role("button", name="Accetta invito", exact=True).click()
        expect(page.get_by_text("Invito accettato correttamente")).to_be_visible()
        righe = db.execute(
            """SELECT s.studio_user_id, w.owner_user_id, s.can_view, s.can_edit FROM studio_clients s JOIN wineries w ON w.id=s.winery_id
               WHERE s.studio_user_id=%s OR w.owner_user_id=%s""", (mittente["id"], mittente["id"])).fetchall()
        nuovo = db.execute("SELECT id FROM users WHERE email=%s", (email,)).fetchone()["id"]
        coppia = (nuovo, cantina["id"]) if tipo != "winery" else (grafico["id"], nuovo)
        assert [tuple(r.values()) for r in righe] == [(*coppia, True, False)]


# ------------------------------------------------------------------ indirizzi vecchi


def prova_vecchio_centro_inviti(nav, cantina, invitato):
    """La vecchia pagina non si apre piu': i suoi pulsanti non sono raggiungibili, quelli buoni sono nel Centro inviti."""
    page = nav.page
    entra(nav, cantina)
    with nav.controllo("/app/winery/invitations", "indirizzo vecchio", "porta al Centro inviti, con l'invito in attesa e i suoi pulsanti"):
        page.goto("/app/winery/invitations")
        expect(page).to_have_url(f"{BASE}/app/invitations")
        riga = page.locator("article.card", has_text=invitato["email"])
        for pulsante in ("Reinvia", "Revoca"):
            expect(riga.get_by_role("button", name=pulsante, exact=True)).to_be_visible()


# ------------------------------------------------------------------ immagine dell'etichetta


def prova_file_dell_etichetta(nav, db, cantina, prepara):  # noqa: F811
    dati, page = prepara("bozza"), nav.page
    casa = f"/app/label/{dati['l']}/image"
    entra(nav, cantina)
    page.goto(casa)
    with nav.controllo("/app/label/…/image", "Apri file", "senza immagini non c'è nessun file da aprire"):
        expect(page.get_by_text("Nessun file")).to_have_count(3)
        expect(page.get_by_role("link", name="Apri file")).to_have_count(0)
    carica_immagine(page, "etichetta.png", figura("PNG", "#0d5c3a"))
    expect(page.get_by_text("Caricato")).to_be_visible()
    percorsi = db.execute("SELECT label_img_thumb, label_img_optimized, label_img_original FROM wine_labels WHERE id=%s", (dati["l"],)).fetchone()
    with Errori() as errori:
        for colonna, percorso in percorsi.items():
            with errori.voce(colonna), nav.controllo("/app/label/…/image", "Apri file", f"{colonna}: in un'altra scheda l'immagine caricata, col suo colore"):
                scheda = segui(page, page.locator(f'a[href="/uploads/{percorso}"]').get_by_text("Apri file", exact=True))
                assert scheda is not page
                expect(scheda.locator("img")).to_have_count(1)
                with Image.open(io.BytesIO(nav.contesto.request.get(scheda.url).body())) as immagine:
                    rosso, verde, blu = immagine.convert("RGB").getpixel((4, 4))
                assert abs(rosso - 0x0d) < 12 and abs(verde - 0x5c) < 12 and abs(blu - 0x3a) < 12
                scheda.close()
    altra = nav.altro_accesso(crea_account(db, "studio"))
    nav.ammetti("403")
    with nav.controllo("/app/label/…/image", "permesso mancante", "chi non lavora sull'etichetta non apre la pagina", "studio"):
        assert altra.goto(casa).status == 403
        expect(altra.get_by_role("link", name="Apri file")).to_have_count(0)
