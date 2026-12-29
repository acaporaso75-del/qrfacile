"""Pagine pubbliche mai fotografate: legali, vetrine dei moduli, verifica dell'email, password, segnalazioni, errori dei moduli."""
from __future__ import annotations

import re

import pytest
from aiuti_etichette import Errori, prepara  # noqa: F401 - prepara e' una fixture
from ambiente import BASE, crea_account
from area_g9_aspetto_scatti import foto
from playwright.sync_api import expect

pytestmark = pytest.mark.area("g9_aspetto_sito")
CHI = "visitatore"
LEGALI = {"note-legali": "/legal", "privacy": "/privacy", "cookie": "/cookies", "termini": "/terms", "affidabilita": "/trust", "ai": "/ai-policy"}
VETRINE = {"menu": "/menu", "quiz": "/quiz", "magazzino": "/warehouse", "eventi": "/events", "interesse": "/register-interest", "guide-it": "/guides/it",
           "guide-en": "/guides/en", "retro": "/guide/retroetichetta", "wine": "/wine", "prezzi": "/pricing"}
SCOPRI = ("index", "wine", "link", "marketing", "vcard", "menu", "events", "quiz", "warehouse")
MODULI = {"cantina": "/register-winery", "studio": "/register-studio", "azienda": "/register-business"}


def prova_g9_pagine_legali(nav):
    with Errori() as errori:
        for nome, indirizzo in LEGALI.items():
            foto(nav, errori, CHI, f"legale-{nome}", indirizzo)


def prova_g9_vetrine(nav):
    with Errori() as errori:
        for nome, indirizzo in {**VETRINE, **{f"scopri-{n}": f"/static/scopri/{n}.html" for n in SCOPRI},
                                **{f"registra-{n}": v for n, v in MODULI.items()}}.items():
            foto(nav, errori, CHI, f"{nome}-aperto", indirizzo, aperti=True)


def indirizzo_nell_email(posta, email, numero=1):
    return re.search(r"https?://\S+", posta.attendi(email, numero)[numero - 1].get_content()).group(0).removeprefix(BASE)


def prova_g9_email_da_verificare(nav, db, posta):
    page, account = nav.page, crea_account(db, "business")
    db.execute("UPDATE users SET email_verified=0, email_verification_required=TRUE WHERE id=%s", (account["id"],))
    nav.ammetti("status of 4")
    nav.entra(account["email"], account["parola"])
    expect(page).to_have_url(re.compile("/verify-email-required"))
    with Errori() as errori:
        foto(nav, errori, "business", "email-da-verificare")
        page.get_by_role("button", name="Invia di nuovo l'email").click()
        foto(nav, errori, "business", "email-inviata")
        link = indirizzo_nell_email(posta, account["email"])
        foto(nav, errori, "business", "email-verificata", link)
        foto(nav, errori, "business", "email-link-usato", link, stato=404)
        page.context.clear_cookies()
        foto(nav, errori, CHI, "email-link-usato", link, stato=404)


def prova_g9_password_dimenticata(nav, db, posta, cantina):
    page = nav.page
    with Errori() as errori:
        page.goto("/forgot-password")
        page.get_by_label("Email", exact=True).fill(cantina["email"])
        page.get_by_role("button", name="Invia link di recupero").click()
        foto(nav, errori, CHI, "password-richiesta")
        link = indirizzo_nell_email(posta, cantina["email"])
        foto(nav, errori, CHI, "password-nuova", link)
        page.get_by_label("Nuova password", exact=True).fill("abcdefgh-prova-1")
        page.get_by_label("Conferma password", exact=True).fill("abcdefgh-prova-2")
        page.get_by_role("button", name="Salva nuova password").click()
        foto(nav, errori, CHI, "password-diverse")
        db.execute("UPDATE password_reset_tokens SET expires_at=1 WHERE user_id=%s", (cantina["id"],))
        foto(nav, errori, CHI, "password-scaduta", link)
        foto(nav, errori, CHI, "password-link-sbagliato", "/reset-password?token=inesistente")
        foto(nav, errori, CHI, "password-cambiata", "/login?reset=1")
        foto(nav, errori, CHI, "account-creato", "/login?created=1")


def prova_g9_segnalazione_e_inviti(nav, prepara):  # noqa: F811
    dati = prepara("pubblicato")
    nav.ammetti("status of 4")
    with Errori() as errori:
        foto(nav, errori, CHI, "segnala", f"/segnala/{dati['slug']}")
        foto(nav, errori, CHI, "invito-inesistente", "/app/invite/studio/accept/inesistente", stato=404)
