"""Passi comuni alle prove di amministrazione e studio: seguire un link, uscire, premere due volte."""
from __future__ import annotations

import re

from ambiente import VINO
from playwright.sync_api import expect
from strumenti import menu_dal_telefono, pulsante_uscita

# commission_ledger esiste solo in produzione: nel repository non c'e' la sua migrazione.
# Le colonne sono ricavate dalle query di studio_payout_ui.py e admin_payouts_ui.py.
COMMISSIONI = """CREATE TABLE IF NOT EXISTS commission_ledger (
    id BIGSERIAL PRIMARY KEY, studio_user_id BIGINT NOT NULL REFERENCES users(id),
    amount_eur NUMERIC NOT NULL, status TEXT NOT NULL, created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    payout_request_id BIGINT REFERENCES payout_requests(id))"""

# nome: (percorso di arrivo, titolo della pagina, testo proprio della pagina)
ARRIVI = {
    "menu": ("/app/start", "QRFACILE · Centro Moduli", "Centro Moduli"),
    "accesso": ("/login", "QRFACILE · Login", "Password dimenticata?"),
    "home": ("/", re.compile("QRFacile"), "QR"),
    "registra-cantina": ("/register-winery", "QRFACILE · Registrazione Cantina", "Crea account Cantina"),
    "termini": ("/terms", "QRFACILE · Termini di servizio", "Termini di servizio"),
    "privacy": ("/privacy", "QRFACILE · Privacy Policy", "Privacy Policy"),
    "crediti": ("/app/billing", "QRFACILE · Crediti e acquisti", "Paghi il QR una volta"),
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
    "legacy": ("/admin/legacy", "QRFACILE · QR storici", "Compatibilità QR storici"),
    "shield": ("/admin/shield", "QRFACILE Shield", "Copertura parziale"),
    "revisione-ai": ("/admin/compliance/ai-review", "Revisione AI", "Revisione umana output AI"),
}


def nome(arrivo):
    return arrivo if isinstance(arrivo, str) else arrivo[0]


def arrivato(page, arrivo):
    percorso, titolo, testo = ARRIVI[arrivo] if isinstance(arrivo, str) else arrivo
    expect(page).to_have_url(re.compile(r"^http://127\.0\.0\.1:8000" + re.escape(percorso) + r"(\?[^#]*)?$"))
    expect(page).to_have_title(titolo)
    expect(page.locator("body")).to_contain_text(testo)
    return True


def segui(page, da, elemento, zona="main", scheda=False):
    """Apre ``da``, preme il link e restituisce la pagina di arrivo: la stessa o la nuova scheda."""
    page.goto(da)
    link = page.locator(zona).get_by_role("link", name=elemento, exact=True)
    if elemento == "Menu":
        link = menu_dal_telefono(page) or link
    if elemento == "Esci":
        link = pulsante_uscita(page, elemento, zona)
    if not scheda:
        link.click()
        return page
    with page.context.expect_page() as attesa:
        link.click()
    return attesa.value


def in_vista(page, ancora):
    expect(page).to_have_url(re.compile(f"#{ancora}$"))
    expect(page.locator(f"#{ancora}")).to_be_in_viewport()
    return True


def uscito(page, db, account):
    """Sessione chiusa davvero: la pagina non si riapre nemmeno con Indietro."""
    arrivato(page, "accesso")
    assert db.execute("SELECT count(*) AS n FROM sessions WHERE user_id=%s", (account["id"],)).fetchone()["n"] == 0
    page.go_back()
    expect(page).to_have_url(re.compile("/login"))
    return True


def entra(nav, account):
    nav.entra(account["email"], account["parola"])
    nav.page.wait_for_url(re.compile("/(app|studio|admin)"))


def scade_la_sessione(db, account):
    db.execute("DELETE FROM sessions WHERE user_id=%s", (account["id"],))


def due_clic(page, pulsante):
    pulsante.dblclick()
    page.wait_for_load_state("networkidle")
