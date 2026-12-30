"""Verifica indipendente dell'aspetto del giro 10: cambiano parole e spazi, non i dati inviati dai moduli né le condizioni."""
from __future__ import annotations

import asyncio
import re
from contextlib import nullcontext
from html import unescape
from html.parser import HTMLParser
from types import SimpleNamespace

import pytest
from starlette.requests import Request

from qrfacile_app import admin_credits_ui, business_card_ui, studio_area, ui_shell
from qrfacile_app.pricing_config import EU_VAT_RATES, QR_PACKS
from tests.test_billing_profile_vat import DE_COMPANY, IT_COMPANY, _form_request, _ui
from tests.test_g6_sito_accesso import AREE, browser, stato, utente  # noqa: F401 - fixture compresa

CATTIVO = "<img src=x onerror=alert(1)>\"'"


class Moduli(HTMLParser):
    """Per ogni modulo: dove va, e di ogni campo nome, tipo, valore, obbligo e scelte con la loro scritta."""

    def __init__(self, html):
        super().__init__()
        self.moduli, self.dentro, self.scelta = [], False, None
        self.feed(html)

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == "form":
            self.dentro = True
            self.moduli.append({"azione": a.get("action"), "metodo": a.get("method"), "tipo": a.get("enctype"), "campi": []})
        elif self.dentro and tag in ("input", "select", "textarea", "button"):
            campo = {k: a.get(k) for k in ("name", "type", "value", "maxlength", "accept", "min", "max", "pattern")}
            campo |= {k: k in a for k in ("required", "readonly", "checked", "disabled")} | {"scelte": [], "scelta": None}
            if campo["name"] == "csrf_token":
                campo["value"] = "gettone"
            self.moduli[-1]["campi"].append(campo)
        elif self.dentro and tag == "option":
            campo = self.moduli[-1]["campi"][-1]
            campo["scelte"].append(a.get("value"))
            if "selected" in a:
                campo["scelta"] = a.get("value")

    def handle_endtag(self, tag):
        if tag == "form":
            self.dentro = False


def modulo(html, azione):
    return next(m for m in Moduli(html).moduli if m["azione"] == azione and m["metodo"] == "post")


def campo(html, azione, nome):
    trovato, = [c for c in modulo(html, azione)["campi"] if c["name"] == nome]
    return trovato


def richiesta(percorso="/"):
    return Request({"type": "http", "method": "GET", "path": percorso, "query_string": b"", "headers": [], "scheme": "https",
                    "server": ("testserver", 443)})


def finto_pg(risposte):
    """Database finto: la prima chiave presente nella richiesta decide le righe."""
    class Cursore:
        def execute(self, sql, _p=None):
            self.righe = next((r for chiave, r in risposte.items() if chiave in sql), [])

        def fetchall(self):
            return list(self.righe)

        def fetchone(self):
            return self.righe[0] if self.righe else None

    return lambda: nullcontext(SimpleNamespace(cursor=lambda **_k: nullcontext(Cursore()), commit=lambda: None))


# --- le stesse pagine servono anche al confronto con il codice di prima ------------------------


def pagina_fattura(monkeypatch, profilo):
    ui = _ui(monkeypatch, {"sql": [], "commits": 0, "profile": profilo})
    return ui.billing_profile_get(_form_request({})).body.decode()


def quieto(monkeypatch):
    monkeypatch.setattr(ui_shell, "_credits_for_email", lambda *a: {"wine": 1, "generic": 1})
    monkeypatch.setattr(ui_shell, "_studio_menu", lambda *a: ({"wine": 1, "generic": 1}, True, False))


def pagina_studio(monkeypatch):
    quieto(monkeypatch)
    monkeypatch.setattr(studio_area, "pg", finto_pg({}))
    monkeypatch.setattr(studio_area, "require_any_role", lambda *a, **k: {"id": 3, "email": "s@example.test", "role": "studio"})
    return studio_area.studio_dashboard(richiesta("/studio")).body.decode()


def pagina_crediti(monkeypatch, motivo="admin_manual_load:regalo", tipo="generic"):
    quieto(monkeypatch)
    movimento = {"user_id": 5, "email": "c@example.test", "role": "winery", "credit_type": tipo, "delta": 2, "reason": motivo,
                 "ref_id": 1, "created_at": 1700000000}
    monkeypatch.setattr(admin_credits_ui, "pg", finto_pg({
        "FROM users": [{"id": 5, "email": "c@example.test", "role": "winery"}], "FROM credit_ledger": [movimento],
        "available_credit_ledger": [{"credit_type": "wine", "bal": 4}, {"credit_type": "generic", "bal": 6}]}))
    monkeypatch.setattr(admin_credits_ui, "require_any_role", lambda *a, **k: {"id": 1, "email": "a@example.test", "role": "admin"})
    return admin_credits_ui.admin_credits_page(richiesta("/admin/credits"), q="5").body.decode()


def pagina_biglietto(dati=None):
    esito = business_card_ui.editor(richiesta(), dati or {"first_name": "Ada", "last_name": "Prova", "region": "BN"}, "a" * 24, 3, True)
    return esito.body.decode() if hasattr(esito, "body") else esito


# --- dati per la fattura ----------------------------------------------------------------------


@pytest.mark.parametrize("salvato, atteso", [(None, "IT"), ("", "IT"), *[(c, c) for c in sorted(EU_VAT_RATES)], ("GB", "GB"), ("US", "US"),
                                            ("it", "it"), ("de", "de")])
def test_il_paese_salvato_resta_scelto_con_la_sua_sigla(monkeypatch, salvato, atteso):
    paese = campo(pagina_fattura(monkeypatch, {**IT_COMPANY, "country": salvato}), "/app/billing-profile", "country")
    assert paese["scelta"] == atteso
    assert set(EU_VAT_RATES) <= set(paese["scelte"]) and len(paese["scelte"]) == len(set(paese["scelte"]))
    assert len(paese["scelte"]) == len(EU_VAT_RATES) + (atteso not in EU_VAT_RATES)


@pytest.mark.parametrize("scelta, salvata", [("IT", "IT"), ("it", "IT"), ("DE", "DE"), ("de", "DE"), ("GR", "GR"), ("GB", "GB")])
def test_si_salva_la_sigla_e_non_il_nome(monkeypatch, scelta, salvata):
    from qrfacile_app.services.billing_profile import FIELDS
    archivio = {"sql": [], "commits": 0, "profile": None}
    ui = _ui(monkeypatch, archivio)
    monkeypatch.setattr(ui, "vies_check", lambda *_a: None)
    base = IT_COMPANY if salvata == "IT" else DE_COMPANY
    asyncio.run(ui.billing_profile_post(_form_request({**base, "country": scelta})))
    valori, = [p for sql, p in archivio["sql"] if sql.startswith("INSERT INTO billing_profiles")]
    assert valori[1 + FIELDS.index("country")] == salvata


def test_i_nomi_dei_paesi_sono_quelli_giusti(monkeypatch):
    html = pagina_fattura(monkeypatch, None)
    coppie = dict(re.findall(r'<option value="([A-Z]{2})"[^>]*>([^<]+)</option>', html))
    assert coppie == {
        "IT": "Italia", "AT": "Austria", "BE": "Belgio", "BG": "Bulgaria", "HR": "Croazia", "CY": "Cipro", "CZ": "Repubblica Ceca",
        "DK": "Danimarca", "EE": "Estonia", "FI": "Finlandia", "FR": "Francia", "DE": "Germania", "GR": "Grecia", "HU": "Ungheria",
        "IE": "Irlanda", "LV": "Lettonia", "LT": "Lituania", "LU": "Lussemburgo", "MT": "Malta", "NL": "Paesi Bassi", "PL": "Polonia",
        "PT": "Portogallo", "RO": "Romania", "SK": "Slovacchia", "SI": "Slovenia", "ES": "Spagna", "SE": "Svezia"}


# --- moduli: nomi, valori e obblighi -----------------------------------------------------------


def test_il_modulo_dell_invito_manda_gli_stessi_dati(monkeypatch):
    html = pagina_studio(monkeypatch)
    invito = modulo(html, "/studio/invite")
    campi = {c["name"]: c for c in invito["campi"] if c["name"]}
    assert set(campi) - {"csrf_token"} == {"winery_email", "mode", "recommended_pack"}
    assert campi["winery_email"]["required"] and not campi["mode"]["required"] and not campi["recommended_pack"]["required"]
    assert campi["mode"]["scelte"] == ["both", "view"]
    assert campi["recommended_pack"]["scelte"] == ["", *QR_PACKS] and campi["recommended_pack"]["scelta"] == ""
    for nome in ("winery_email", "mode", "recommended_pack"):
        ident, = re.findall(rf'<(?:input|select)[^>]*id="([^"]+)"[^>]*name="{nome}"', html)
        assert html.count(f'id="{ident}"') == 1 and html.count(f'<label for="{ident}">') == 1


def test_i_crediti_si_leggono_in_parole_ma_si_inviano_come_prima(monkeypatch):
    html = pagina_crediti(monkeypatch)
    assert campo(html, "/admin/credits/load", "credit_type")["scelte"] == ["wine", "generic"]
    assert "QR vino: <b>4</b>" in html and "QR link: <b>6</b>" in html  # i due saldi non sono scambiati
    assert "Aggiunti a mano: regalo" in html


@pytest.mark.parametrize("motivo, tipo", [(f"admin_manual_load:{CATTIVO}", "generic"), (f"admin_manual_{CATTIVO}", CATTIVO)])
def test_i_nuovi_testi_dei_crediti_non_diventano_codice(monkeypatch, motivo, tipo):
    html = pagina_crediti(monkeypatch, motivo, tipo)
    assert "<img src=x" not in html and CATTIVO in unescape(html)


@pytest.mark.parametrize("motivo, letto", [
    ("admin_manual_load", "Aggiunti a mano"), ("admin_manual_load:", "Aggiunti a mano"), ("admin_manual_adjust:a:b", "Tolti a mano: a:b"),
    ("admin_manual_altro:x", "admin_manual_altro: x"), ("", "")])
def test_il_motivo_non_perde_parti(motivo, letto):
    assert admin_credits_ui._reason_text(motivo) == letto


def test_il_biglietto_ha_tutti_i_campi_una_volta_sola():
    html = pagina_biglietto({"first_name": CATTIVO, "last_name": "Prova", "region": "BN"})
    campi = [c for m in Moduli(html).moduli for c in m["campi"]]
    for nome, (_, massimo) in business_card_ui.FIELDS.items():
        presenti = [c for c in campi if c["name"] == nome]
        # i campi con la scelta del modello o del colore non hanno una lunghezza
        assert len(presenti) == 1 and presenti[0]["maxlength"] in (str(massimo), None), nome
    assert next(c for c in campi if c["name"] == "region")["value"] == "BN"
    nomi = [c["name"] for c in campi]
    assert nomi[nomi.index("city") + 1] == "region"  # subito dopo: prima c'erano altri campi in mezzo
    assert {c["name"] for c in campi if c["required"]} == {"first_name", "last_name"}
    assert "<img src=x" not in html


# --- pagina Prezzi ----------------------------------------------------------------------------


def intestazione(html):
    return re.search(r'<div class="topbar public-topbar.*?(?=<main)', html, re.S)[0]


def pulsanti(html):
    return [(re.search(r"""href=["']([^"']+)""", a)[1], unescape(testo), "btn-primary" in a)
            for a, testo in re.findall(r"(<a class=[\"']btn[^>]*>)([^<]+)</a>", intestazione(html))]


@pytest.mark.parametrize("verificata", [1, 0])
@pytest.mark.parametrize("ruolo", AREE)
def test_pulsanti_dei_prezzi_per_visitatore_e_per_ogni_ruolo(stato, ruolo, verificata):  # noqa: F811
    fuori = browser().get("/pricing").text
    assert pulsanti(fuori) == [("/login", "Accedi", False), ("/register-winery", "Registrati come Cantina", True),
                               ("/register-studio", "Registrati come Studio Grafico", False)]
    assert pulsanti(browser("scaduta").get("/pricing").text) == pulsanti(fuori)
    stato.utente = utente(ruolo, email_verified=verificata)
    dentro = browser("buona").get("/pricing").text
    area = AREE[ruolo] if verificata or ruolo == "admin" else f"/verify-email-required?next={AREE[ruolo]}"
    assert pulsanti(dentro) == [(area, "La tua area", False)]
    assert "/register-" not in intestazione(dentro)


def test_la_demo_usa_la_virgola_e_gli_stessi_numeri(stato):  # noqa: F811
    html = browser().get("/demo/public-label").text
    for valore in ("310 kJ / 74 kcal", "<b>1,2 g<br><small>Zuccheri 0,8 g</small></b>", "0 g / 0 g"):
        assert valore in html
