"""«Apri QRFacile Wine»: dove deve arrivare ogni persona, e la prova che il clic da solo non crea ne' cambia nulla."""
from __future__ import annotations

from contextlib import contextmanager

from ambiente import BASE
from playwright.sync_api import expect

ATTIVA, CRUSCOTTO = "/app/modules/wine/activate", "/app/dashboard"
APRI = "Apri QRFacile Wine"
# Ruolo scritto nel menu e titolo del cruscotto; quello della cantina dipende dai suoi vini.
CHI_E = {"cantina": ("Cantina", ""), "studio": ("Studio grafico", "Inizia collegando una cantina"),
         "collaboratore": ("Collaboratore", "Inizia collegando una cantina"), "admin": ("Admin", "Seleziona una cantina")}


def dove_si_aprono_i_vini(ruolo):
    return {"visitatore": f"/login?next={ATTIVA}", "business": ATTIVA}.get(ruolo, CRUSCOTTO)


def arrivo_wine(page, ruolo):
    """Il visitatore entra, l'azienda senza Wine puo' attivarlo, gli altri trovano il loro cruscotto dei vini."""
    expect(page).to_have_url(BASE + dove_si_aprono_i_vini(ruolo))
    if ruolo == "visitatore":
        expect(page.get_by_role("heading", level=1)).to_have_text("Accedi a QRFACILE")
        expect(page.get_by_label("Email", exact=True)).to_be_editable()
    elif ruolo == "business":
        expect(page.get_by_role("heading", name="Attiva QRFacile Wine", exact=True)).to_be_visible()
        expect(page.get_by_label("Nome della cantina")).to_be_editable()
        expect(page.get_by_role("button", name="Attiva Wine", exact=True)).to_be_enabled()
    else:
        nome, titolo = CHI_E[ruolo]
        expect(page.locator(".sidebarUserRole")).to_have_text(nome)
        expect(page.locator(".dashboardWrap")).to_be_visible()
        expect(page.locator(".dashboardWrap")).to_contain_text(titolo)


def conti(db):
    """Tutto cio' che l'attivazione di Wine scrive: cantine, crediti e tipo degli account."""
    return (db.execute("SELECT id, owner_user_id, name FROM wineries ORDER BY id").fetchall(),
            db.execute("SELECT count(*) AS n FROM credit_ledger").fetchone(),
            db.execute("SELECT id, role FROM users ORDER BY id").fetchall())


@contextmanager
def nulla_di_nuovo(db):
    prima = conti(db)
    yield
    assert conti(db) == prima, "il clic ha creato o cambiato qualcosa"
