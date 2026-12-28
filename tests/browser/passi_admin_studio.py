"""Passi comuni alle prove di amministrazione e studio: seguire un link, uscire, premere due volte."""
from __future__ import annotations

import re

from ambiente import VINO
from playwright.sync_api import expect

# commission_ledger esiste solo in produzione: nel repository non c'e' la sua migrazione.
# Le colonne sono ricavate dalle query di studio_payout_ui.py e admin_payouts_ui.py.
COMMISSIONI = """CREATE TABLE IF NOT EXISTS commission_ledger (
    id BIGSERIAL PRIMARY KEY, studio_user_id BIGINT NOT NULL REFERENCES users(id),
    amount_eur NUMERIC NOT NULL, status TEXT NOT NULL, created_at TIMESTAMPTZ NOT NULL DEFAULT now())"""

# nome: (percorso di arrivo, titolo della pagina, testo proprio della pagina)
ARRIVI = {
    "menu": ("/app/start", "QRFACILE · Centro Moduli", "Centro Moduli"),
    "accesso": ("/login", "QRFACILE · Login", "Password dimenticata?"),
    "home": ("/", re.compile("QRFacile"), "QR"),
    "registra-cantina": ("/register-winery", "QRFACILE · Registrazione Cantina", "Crea account Cantina"),
    "termini": ("/terms", "QRFACILE · Termini di servizio", "Termini di servizio"),
    "privacy": ("/privacy", "QRFACILE · Privacy Policy", "Privacy Policy"),
    "crediti": ("/app/billing", "QRFACILE · Billing", "Paghi il QR una volta"),
    "studio": ("/studio", "QRFACILE · Studio", "Cantine collegate"),
    "profilo": ("/studio/settings", "QRFACILE · Profilo Studio", "Profilo Studio"),
    "admin": ("/admin", "QRFACILE · Admin", "Statistiche piattaforma"),
    "bacheca-admin": ("/app/dashboard", "QRFACILE · Dashboard", "Nessun contesto cantina attivo"),
    "bacheca-vini": ("/app/dashboard", "QRFACILE · Dashboard", VINO),
    "ricerca": ("/app/labels/search", "QRFACILE · Ricerca etichette", "Stai lavorando nel contesto della cantina attiva."),
    "crediti-admin": ("/admin/credits", "QRFACILE · Crediti manuali", "Ultimi movimenti manuali"),
    "paypal": ("/admin/paypal-webhooks", "QRFACILE · Eventi PayPal", "La revisione non esegue rimborsi"),
    "fatture": ("/admin/invoices", "QRFACILE · Fatturazione", "Ordini pagati da fatturare in Danea"),
    "moduli": ("/admin/modules", "QRFACILE · Moduli", "Vendite Link Italia"),
    "segnalazioni": ("/admin/abuse-reports", "QRFACILE · Segnalazioni", "Contenuti segnalati dei QR Link"),
    "legacy": ("/admin/legacy", "QRFACILE · Legacy", "Compatibilità QR storici"),
    "shield": ("/admin/shield", "QRFACILE Shield", "Copertura parziale"),
    "revisione-ai": ("/admin/compliance/ai-review", "Revisione AI", "Revisione umana output AI"),
}


def arrivato(page, arrivo):
    percorso, titolo, testo = ARRIVI[arrivo] if isinstance(arrivo, str) else arrivo
    expect(page).to_have_url(re.compile(r"^http://127\.0\.0\.1:8000" + re.escape(percorso) + r"(\?[^#]*)?$"))
    expect(page).to_have_title(titolo)
    expect(page.locator("body")).to_contain_text(testo)


def segui(nav, da, pagina, elemento, arrivo, ruolo, zona="main", scheda=False):
    """Apre ``da``, preme il link e controlla indirizzo, titolo e testo della pagina di arrivo."""
    page = nav.page
    page.goto(da)
    link = page.locator(zona).get_by_role("link", name=elemento, exact=True)
    nome = arrivo if isinstance(arrivo, str) else arrivo[1]
    with nav.controllo(pagina, elemento, f"apre la pagina giusta: {nome}", ruolo):
        if scheda:
            with page.context.expect_page() as attesa:
                link.click()
            arrivato(attesa.value, arrivo)
            attesa.value.close()
        else:
            link.click()
            arrivato(page, arrivo)


def segui_ancora(nav, da, pagina, elemento, ancora, ruolo):
    page = nav.page
    page.goto(da)
    with nav.controllo(pagina, elemento, f"porta nella pagina a #{ancora}", ruolo):
        page.locator("main").get_by_role("link", name=elemento, exact=True).click()
        expect(page).to_have_url(re.compile(f"#{ancora}$"))
        expect(page.locator(f"#{ancora}")).to_be_in_viewport()


def esci(nav, db, account, da, pagina, ruolo):
    page = nav.page
    page.goto(da)
    with nav.controllo(pagina, "Logout", "sessione chiusa: la pagina non si riapre, nemmeno con Indietro", ruolo):
        page.locator(".topbar-actions").get_by_role("link", name="Logout", exact=True).click()
        arrivato(page, "accesso")
        assert db.execute("SELECT count(*) AS n FROM sessions WHERE user_id=%s", (account["id"],)).fetchone()["n"] == 0
        page.go_back()
        expect(page).to_have_url(re.compile("/login"))


def entra(nav, account):
    nav.entra(account["email"], account["parola"])
    nav.page.wait_for_url(re.compile("/(app|studio|admin)"))


def scade_la_sessione(db, account):
    db.execute("DELETE FROM sessions WHERE user_id=%s", (account["id"],))


def due_clic(page, pulsante):
    pulsante.dblclick()
    page.wait_for_load_state("networkidle")
