"""Area 1: registrazione cantina, verifica email, login, errori, sessione, uscita."""
from __future__ import annotations

import re
import secrets
import time

import pytest
from ambiente import BASE, USCITA
from playwright.sync_api import expect
from strumenti import pulsante_uscita, stesso_aspetto

pytestmark = pytest.mark.area("accesso")
FATTO = re.compile(r"/app/dashboard")


def nuova():
    codice = secrets.token_hex(5)
    return {"email": f"nuova-{codice}@example.test", "parola": secrets.token_urlsafe(16), "nome": f"Cantina Riva {codice}"}


def compila(page, dati, *, conferma=None):
    page.goto("/register-winery")
    page.get_by_label("Email", exact=True).fill(dati["email"])
    page.get_by_label("Password", exact=True).fill(dati["parola"])
    page.get_by_label("Conferma password", exact=True).fill(conferma or dati["parola"])
    page.get_by_label("Nome cantina", exact=True).fill(dati["nome"])
    page.locator("input[name=terms_accepted]").check()
    page.locator("input[name=privacy_acknowledged]").check()


def registra(page):
    page.get_by_role("button", name="Crea account Cantina").click()


def collegamento(messaggio):
    testo = messaggio.get_content()
    trovati = re.findall(r"https?://\S+", testo)
    assert len(trovati) == 1, testo
    assert trovati[0].startswith(f"{BASE}/verify-email/"), trovati[0]
    return trovati[0]


def utente(db, email):
    return db.execute("SELECT * FROM users WHERE email=%s", (email,)).fetchone()


def sessioni(db, utente_id):
    return db.execute("SELECT count(*) AS n FROM sessions WHERE user_id=%s", (utente_id,)).fetchone()["n"]


def prova_registrazione_verifica_e_primo_accesso(nav, db, posta):
    page, dati = nav.page, nuova()
    with nav.controllo("/register-winery", "Crea account Cantina", "account creato e avviso di controllare l'email", "visitatore"):
        compila(page, dati)
        registra(page)
        expect(page).to_have_url(re.compile(r"/login\?created=1"))
        expect(page.get_by_text("Account creato. Ti abbiamo inviato un’email")).to_be_visible()

    with nav.controllo("/register-winery", "Crea account Cantina", "utente, cantina, 3 crediti e 2 accettazioni salvati", "visitatore"):
        riga = utente(db, dati["email"])
        assert riga["role"] == "winery" and not riga["email_verified"] and riga["email_verification_required"]
        assert riga["pass_hash"] != dati["parola"]
        assert db.execute("SELECT name FROM wineries WHERE owner_user_id=%s", (riga["id"],)).fetchone()["name"] == dati["nome"]
        saldo = db.execute("SELECT sum(delta) AS n FROM credit_ledger WHERE user_id=%s AND credit_type='wine'", (riga["id"],))
        assert saldo.fetchone()["n"] == 3
        documenti = db.execute("SELECT document_key FROM legal_acceptances WHERE user_id=%s ORDER BY 1", (riga["id"],)).fetchall()
        assert [d["document_key"] for d in documenti] == ["privacy", "terms"]

    with nav.controllo("email di verifica", "messaggio", "un solo messaggio al nuovo indirizzo con il collegamento", "visitatore"):
        messaggio = posta.attendi(dati["email"])[0]
        assert "Verifica" in messaggio["Subject"]
        link = collegamento(messaggio)
        assert len(posta.per(dati["email"])) == 1

    with nav.controllo("/login", "Entra", "prima della verifica l'area riservata resta chiusa", "visitatore"):
        nav.entra(dati["email"], dati["parola"])
        expect(page).to_have_url(re.compile("/verify-email-required"))
        expect(page.get_by_text(dati["email"])).to_be_visible()
        page.goto("/app/dashboard")
        expect(page).to_have_url(re.compile("/verify-email-required"))

    with nav.controllo("/verify-email/…", "collegamento nell'email", "email confermata e salvata"):
        page.goto(link)
        expect(page.get_by_text("Email verificata", exact=True)).to_be_visible()
        assert utente(db, dati["email"])["email_verified"] == 1

    with nav.controllo("/verify-email/…", "Vai alla tua area", "chi è già entrato arriva alla dashboard senza rifare l'accesso", "cantina"):
        page.locator("main").get_by_role("link", name="Vai alla tua area", exact=True).click()
        expect(page).to_have_url(FATTO)
        expect(page.get_by_text(dati["email"])).to_be_visible()
    with nav.controllo("/login", "Entra", "login e arrivo sulla dashboard", "visitatore"):
        nav.entra(dati["email"], dati["parola"])
        expect(page).to_have_url(FATTO)
        expect(page.get_by_text(dati["email"])).to_be_visible()

    with nav.controllo("/verify-email/…", "collegamento già usato", "rifiutato con un messaggio chiaro"):
        nav.ammetti("404")
        risposta = page.goto(link)
        assert risposta.status == 404
        expect(page.get_by_text("Collegamento non valido")).to_be_visible()


def _in_attesa_di_verifica(nav, posta):
    dati = nuova()
    compila(nav.page, dati)
    registra(nav.page)
    expect(nav.page).to_have_url(re.compile(r"/login\?created=1"))
    primo = collegamento(posta.attendi(dati["email"])[0])
    nav.entra(dati["email"], dati["parola"])
    expect(nav.page).to_have_url(re.compile("/verify-email-required"))
    return dati, primo


def prova_nuovo_invio_della_verifica(nav, db, posta):
    page = nav.page
    dati, primo = _in_attesa_di_verifica(nav, posta)
    with nav.controllo("/verify-email-required", "Invia di nuovo l'email", "arriva un secondo messaggio con un collegamento nuovo"):
        page.get_by_role("button", name="Invia di nuovo l'email").click()
        secondo = collegamento(posta.attendi(dati["email"], 2)[1])
        assert secondo != primo
    with nav.controllo("/verify-email/…", "vecchio collegamento", "non più valido, account ancora da verificare"):
        nav.ammetti("404")
        assert page.goto(primo).status == 404
        assert utente(db, dati["email"])["email_verified"] == 0
    with nav.controllo("/verify-email/…", "nuovo collegamento", "email confermata"):
        page.goto(secondo)
        expect(page.get_by_text("Email verificata", exact=True)).to_be_visible()
        assert utente(db, dati["email"])["email_verified"] == 1


def prova_nuovo_invio_conferma_a_schermo(nav, posta):
    page = nav.page
    dati, _ = _in_attesa_di_verifica(nav, posta)
    with nav.controllo("/verify-email-required", "Invia di nuovo l'email", "la pagina conferma «Email di verifica inviata»"):
        page.get_by_role("button", name="Invia di nuovo l'email").click()
        posta.attendi(dati["email"], 2)
        expect(page.get_by_text("Email di verifica inviata")).to_be_visible()


@pytest.mark.parametrize("campo", ["email", "password", "password_confirm", "name", "terms_accepted", "privacy_acknowledged"])
def prova_registrazione_campo_vuoto(nav, db, campo):
    page, dati = nav.page, nuova()
    invii = []
    page.on("request", lambda r: invii.append(r.url) if r.method == "POST" else None)
    with nav.controllo("/register-winery", "Crea account Cantina", f"campo {campo} vuoto: il browser lo segnala e non invia nulla", "visitatore"):
        compila(page, dati)
        elemento = page.locator(f"input[name={campo}]")
        if elemento.get_attribute("type") == "checkbox":
            elemento.uncheck()
        else:
            elemento.fill("")
        registra(page)
        expect(elemento).to_be_focused()
        assert elemento.evaluate("e => e.validity.valueMissing && e.validationMessage !== ''")
        assert not invii and utente(db, dati["email"]) is None


def prova_registrazione_errori_del_server(nav, db, posta, cantina):
    page = nav.page
    nav.ammetti("422")  # la risposta con l'errore, letta senza ricaricare la pagina
    with nav.controllo("/register-winery", "Crea account Cantina", "password diverse: errore e nessun account", "visitatore"):
        dati = nuova()
        compila(page, dati, conferma=secrets.token_urlsafe(16))
        registra(page)
        expect(page.get_by_role("alert")).to_contain_text("Le password non coincidono")
        assert utente(db, dati["email"]) is None
    with nav.controllo("/register-winery", "Crea account Cantina", "nome fatto di soli spazi: errore e nessun account", "visitatore"):
        dati = {**nuova(), "nome": "   "}
        compila(page, dati)
        registra(page)
        expect(page.get_by_role("alert")).to_contain_text("Indica il nome della cantina")
        assert utente(db, dati["email"]) is None
    with nav.controllo("/register-winery", "Crea account Cantina", "email già registrata: errore, nessun doppione, nessuna email", "visitatore"):
        compila(page, {**nuova(), "email": cantina["email"]})
        registra(page)
        expect(page.get_by_role("alert")).to_contain_text(re.compile("Email gi[aà] registrata"))
        assert db.execute("SELECT count(*) AS n FROM users WHERE email=%s", (cantina["email"],)).fetchone()["n"] == 1
        assert not posta.per(cantina["email"])
    with nav.controllo("/register-winery", "Crea account Cantina", "password corta: il browser non invia il modulo", "visitatore"):
        dati = nuova()
        compila(page, dati)
        for nome in ("Password", "Conferma password"):
            page.get_by_label(nome, exact=True).fill("")
            page.get_by_label(nome, exact=True).press_sequentially("corta")
        registra(page)
        assert page.get_by_label("Password", exact=True).evaluate("e => e.validity.tooShort")
        assert utente(db, dati["email"]) is None


def prova_login_giusto_e_sbagliato(nav, db, cantina):
    page = nav.page
    for caso, email in (("password sbagliata", cantina["email"]), ("email sconosciuta", nuova()["email"])):
        with nav.controllo("/login", "Entra", f"{caso}: errore «Email o password sbagliate» e nessuna sessione", "visitatore"):
            nav.entra(email, secrets.token_urlsafe(16))
            expect(page.get_by_role("alert")).to_contain_text("Email o password sbagliate")
            assert sessioni(db, cantina["id"]) == 0
            assert not [c for c in nav.contesto.cookies() if c["name"] == "session_token"]
    with nav.controllo("/login", "Entra", "dashboard aperta e sessione salvata", "visitatore"):
        nav.entra(cantina["email"], cantina["parola"])
        expect(page).to_have_url(FATTO)
        assert sessioni(db, cantina["id"]) == 1
        cookie = next(c for c in nav.contesto.cookies() if c["name"] == "session_token")
        assert cookie["httpOnly"] and cookie["sameSite"] == "Lax"


@pytest.mark.parametrize("campo", ["Email", "Password"])
def prova_login_campo_vuoto(nav, db, cantina, campo):
    page = nav.page
    with nav.controllo("/login", "Entra", f"campo {campo} vuoto: il browser lo segnala e non invia nulla", "visitatore"):
        invii = []
        page.on("request", lambda r: invii.append(r.url) if r.method == "POST" else None)
        page.goto("/login")
        page.get_by_label("Email", exact=True).fill(cantina["email"])
        page.get_by_label("Password", exact=True).fill(cantina["parola"])
        page.get_by_label(campo, exact=True).fill("")
        page.get_by_role("button", name="Entra", exact=True).click()
        expect(page.get_by_label(campo, exact=True)).to_be_focused()
        assert page.get_by_label(campo, exact=True).evaluate("e => e.validity.valueMissing")
        assert not invii and sessioni(db, cantina["id"]) == 0


def _scade(nav, db, cantina):
    nav.entra(cantina["email"], cantina["parola"])
    expect(nav.page).to_have_url(FATTO)
    # Il cookie deve durare più della sessione, altrimenti l'avviso non comparirebbe mai.
    cookie = next(c for c in nav.contesto.cookies() if c["name"] == "session_token")
    assert cookie["expires"] > time.time() + 15 * 86400
    db.execute("UPDATE sessions SET created_at=%s WHERE user_id=%s", (int(time.time()) - 15 * 86400, cantina["id"]))


def prova_sessione_scaduta(nav, db, cantina):
    page = nav.page
    _scade(nav, db, cantina)
    with nav.controllo("/app/new-wine-master", "sessione scaduta", "si torna al login senza vedere l'area riservata"):
        page.goto("/app/new-wine-master")
        expect(page).to_have_url(re.compile("/login"))
        expect(page.get_by_text(cantina["email"])).to_have_count(0)
    with nav.controllo("/login", "Entra", "dopo il login si torna alla pagina chiesta", "visitatore"):
        page.get_by_label("Email", exact=True).fill(cantina["email"])
        page.get_by_label("Password", exact=True).fill(cantina["parola"])
        page.get_by_role("button", name="Entra", exact=True).click()
        expect(page).to_have_url(re.compile("/app/new-wine-master$"))


def prova_sessione_scaduta_avvisa(nav, db, cantina):
    _scade(nav, db, cantina)
    with nav.controllo("/login", "sessione scaduta", "avviso «La sessione è scaduta. Accedi di nuovo.»"):
        nav.page.goto("/app/dashboard")
        expect(nav.page).to_have_url(re.compile("/login"))
        expect(nav.page.get_by_text("La sessione è scaduta. Accedi di nuovo.")).to_be_visible()


def prova_uscita(nav, db, cantina):
    page = nav.page
    nav.entra(cantina["email"], cantina["parola"])
    expect(page).to_have_url(FATTO)
    vecchi = nav.contesto.cookies()
    with nav.controllo("/app/dashboard", "Esci", "sessione cancellata e ritorno al login"):
        page.locator('form[method="post"][action="/logout"] button:visible').first.click()
        expect(page).to_have_url(re.compile("/login"))
        assert sessioni(db, cantina["id"]) == 0
        assert not [c for c in nav.contesto.cookies() if c["name"] == "session_token"]
    with nav.controllo("/app/dashboard", "tasto Indietro", "i dati della cantina non riappaiono"):
        page.go_back()
        expect(page).to_have_url(re.compile("/login"))
    with nav.controllo("/app/dashboard", "vecchio cookie", "non riapre la sessione chiusa"):
        nav.contesto.add_cookies(vecchi)
        page.goto("/app/dashboard")
        expect(page).to_have_url(re.compile("/login"))


def prova_uscita_dal_vecchio_indirizzo(nav, db, cantina):
    page = nav.page
    nav.entra(cantina["email"], cantina["parola"])
    expect(page).to_have_url(FATTO)
    with nav.controllo("/logout", "Resta collegato", "aprire la pagina non chiude la sessione"):
        page.goto("/logout")
        expect(page.get_by_role("heading", name="Vuoi uscire dal tuo account?")).to_be_visible()
        assert sessioni(db, cantina["id"]) == 1
        stesso_aspetto(pulsante_uscita(page, "Esci dall’account", "main"), page.get_by_role("link", name="Resta collegato"))
        page.wait_for_load_state()  # senza lo stile la larghezza non vale
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
        page.screenshot(path=USCITA / f"uscita-conferma-{nav.vista}.png")
        page.get_by_role("link", name="Resta collegato").click()
        expect(page).to_have_url(re.compile("/app/start$"))
    with nav.controllo("/logout", "Esci dall’account", "sessione cancellata e ritorno al login"):
        page.goto("/logout")
        pulsante_uscita(page, "Esci dall’account", "main").click()
        expect(page).to_have_url(re.compile("/login$"))
        assert sessioni(db, cantina["id"]) == 0


def prova_uscita_con_sessione_scaduta(nav, db, cantina):
    page = nav.page
    nav.entra(cantina["email"], cantina["parola"])
    expect(page).to_have_url(FATTO)
    page.goto("/app/dashboard?view=full")
    stesso_aspetto(pulsante_uscita(page, "Esci", ".topbar"), page.locator('.topbar-actions a[href="/app/billing"]'))
    page.wait_for_load_state()  # senza lo stile la larghezza non vale
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    page.screenshot(path=USCITA / f"uscita-dashboard-{nav.vista}.png")
    page.locator(".sidebarFooter").screenshot(path=USCITA / f"uscita-menu-{nav.vista}.png")
    db.execute("DELETE FROM sessions WHERE user_id=%s", (cantina["id"],))
    with nav.controllo("/app/dashboard", "Esci", "a sessione gia' scaduta esce senza errori"):
        pulsante_uscita(page, "Esci", ".topbar").click()
        expect(page).to_have_url(re.compile("/login$"))
        assert not [c for c in nav.contesto.cookies() if c["name"] == "session_token"]


def link_recupero(messaggio):
    trovati = re.findall(r"https?://\S+", messaggio.get_content())
    assert len(trovati) == 1 and trovati[0].startswith(f"{BASE}/reset-password?token="), trovati
    return trovati[0]


def chiede_recupero(page, email):
    page.goto("/login")
    page.get_by_role("link", name="Password dimenticata?").click()
    expect(page).to_have_url(re.compile("/forgot-password$"))
    page.get_by_label("Email", exact=True).fill(email)
    page.get_by_role("button", name="Invia link di recupero").click()
    expect(page.get_by_role("status")).to_contain_text("Se l’email è registrata, riceverai un link")


def sceglie_password(page, parola, conferma=None):
    page.get_by_label("Nuova password", exact=True).fill(parola)
    page.get_by_label("Conferma password", exact=True).fill(conferma or parola)
    page.get_by_role("button", name="Salva nuova password").click()


def prova_recupero_password(nav, db, posta, cantina):
    page, nuova_parola = nav.page, secrets.token_urlsafe(16)
    altrove = nav.altro_accesso(cantina)
    with nav.controllo("/login", "Password dimenticata?", "si apre la richiesta di recupero", "visitatore"):
        page.goto("/login")
        page.get_by_role("link", name="Password dimenticata?").click()
        expect(page.get_by_role("heading", name="Recupero password")).to_be_visible()
    with nav.controllo("/forgot-password", "Invia link di recupero", "un solo messaggio con il collegamento", "visitatore"):
        chiede_recupero(page, cantina["email"])
        link = link_recupero(posta.attendi(cantina["email"])[0])
        assert len(posta.per(cantina["email"])) == 1
    with nav.controllo("/reset-password", "Salva nuova password", "password diverse: errore e password invariata", "visitatore"):
        prima = utente(db, cantina["email"])["pass_hash"]
        page.goto(link)
        sceglie_password(page, nuova_parola, secrets.token_urlsafe(16))
        expect(page.get_by_role("alert")).to_contain_text("Le password non coincidono")
        assert utente(db, cantina["email"])["pass_hash"] == prima
    with nav.controllo("/reset-password", "Salva nuova password", "password cambiata e sessioni aperte chiuse", "visitatore"):
        sceglie_password(page, nuova_parola)
        expect(page).to_have_url(re.compile("/login\\?reset=1"))
        expect(page.get_by_text("Password aggiornata. Ora puoi accedere.")).to_be_visible()
        assert sessioni(db, cantina["id"]) == 0
        altrove.goto("/app/dashboard")
        expect(altrove).to_have_url(re.compile("/login"))
    with nav.controllo("/login", "Entra", "la vecchia password è rifiutata", "visitatore"):
        nav.entra(cantina["email"], cantina["parola"])
        expect(page.get_by_role("alert")).to_contain_text("Email o password sbagliate")
    with nav.controllo("/login", "Entra", "la nuova password apre la dashboard", "visitatore"):
        nav.entra(cantina["email"], nuova_parola)
        expect(page).to_have_url(FATTO)
    with nav.controllo("/reset-password", "collegamento già usato", "rifiutato con un messaggio chiaro", "visitatore"):
        page.goto(link)
        expect(page.get_by_text("Link di recupero già usato")).to_be_visible()
        expect(page.get_by_role("button", name="Salva nuova password")).to_have_count(0)


def prova_recupero_password_email_sconosciuta(nav, posta):
    with nav.controllo("/forgot-password", "Invia link di recupero", "stessa risposta e nessun messaggio per un'email sconosciuta", "visitatore"):
        email = nuova()["email"]
        chiede_recupero(nav.page, email)
        nav.page.wait_for_timeout(1000)
        assert not posta.per(email)


def prova_recupero_password_collegamento_scaduto(nav, db, posta, cantina):
    page = nav.page
    chiede_recupero(page, cantina["email"])
    link = link_recupero(posta.attendi(cantina["email"])[0])
    with nav.controllo("/reset-password", "collegamento scaduto", "rifiutato e possibilità di chiederne un altro", "visitatore"):
        db.execute("UPDATE password_reset_tokens SET expires_at=%s WHERE user_id=%s", (int(time.time()) - 60, cantina["id"]))
        page.goto(link)
        expect(page.get_by_text("Link di recupero scaduto")).to_be_visible()
        page.locator("main").get_by_role("link", name="Richiedi nuovo link").click()
        expect(page).to_have_url(re.compile("/forgot-password$"))


def prova_collaudo_del_controllo_della_console(nav):
    """Guasti provocati apposta: se il controllo non li vedesse, le altre prove varrebbero poco."""
    page = nav.page
    with nav.controllo("/login", "guasti provocati apposta", "il controllo vede errore di console, eccezione, risorsa assente e rete esterna", "visitatore"):
        page.goto("/login")
        assert nav.imprevisti() == []
        page.evaluate("console.error('guasto-console')")
        page.evaluate("setTimeout(() => { throw new Error('guasto-javascript') }, 0)")
        page.evaluate("fetch('/pagina/che/non/esiste')")
        page.wait_for_timeout(300)
        # Per ultima: le risorse esterne le ferma gia' la CSP dell'app, una navigazione no.
        page.evaluate("setTimeout(() => { location.href = 'https://esterno.example.test/' }, 0)")
        attesi = ("guasto-console", "guasto-javascript", "404", "richiesta esterna bloccata")
        for _ in range(50):
            if all(any(a in p for p in nav.imprevisti()) for a in attesi):
                break
            page.wait_for_timeout(100)
        for atteso in attesi:
            assert any(atteso in p for p in nav.imprevisti()), f"non visto: {atteso}; visti: {nav.imprevisti()}"
        nav.problemi.clear()
