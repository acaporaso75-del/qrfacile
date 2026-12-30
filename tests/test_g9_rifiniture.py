"""Rifiniture del giro 9: passo aperto, codice degli imballaggi, contrasto, assistenza, codice sbagliato e parole semplici."""
import json
import re
from contextlib import nullcontext
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi import HTTPException, Request

from qrfacile_app import (
    ai_registry_ui,
    ai_review_ui,
    business_card_ui,
    checkout_ui,
    error_pages,
    guided_flow,
    label_compliance_ui,
    label_history_ui,
    label_media_ui,
    pricing_ui,
    public,
    smartcard_sales,
    wine_compliance_ui,
)
from qrfacile_app.auth_routes import EMAIL_TAKEN
from qrfacile_app.services.recycling_catalog import validate_recycling_items
from qrfacile_app.shield import admin as shield_admin
from tests.test_g6_sito_accesso import browser, stato, utente  # noqa: F401 - fixture compresa
from tests.test_g8_accesso import INVITO, LINK, aperto  # noqa: F401 - fixture compresa

UN_GIORNO = 1767000600  # 29/12/2025 alle 10:30 in Italia


def richiesta(percorso="/", accetta=b"text/html"):
    return Request({"type": "http", "method": "GET", "scheme": "https", "path": percorso, "query_string": b"",
                    "headers": [(b"host", b"example.test"), (b"accept", accetta)], "client": ("127.0.0.1", 1)})


def senza_codice(html):
    """Solo ciò che si legge: niente stile, script o segni."""
    return " ".join(re.sub(r"<[^>]*>", " ", re.sub(r"(?s)<(style|script)\b.*?</\1>", " ", html)).split())


# --- dati obbligatori -------------------------------------------------------------------------


def test_ogni_scheda_conosce_il_suo_passo():
    html = wine_compliance_ui._section_tabs_html(set())
    schede = json.loads(re.search(r"const tabs = (\[.*?\]);", html)[1])
    nomi = [nome for _, nome in guided_flow.STEPS]
    assert {s["key"]: nomi[s["step"] - 1] for s in schede} == {
        "ingredients": "Ingredienti e allergeni", "nutrition": "Valori nutrizionali", "recycling": "Riciclabilità", "more": "Controllo finale"}


def test_il_codice_e_chiesto_dal_server_solo_per_le_parti_compilate():
    """La regola del server, che questa pagina deve raccontare: una parte lasciata vuota non chiede nulla."""
    assert validate_recycling_items({"box": {}, "other": {"code": "-"}})["missing_codes"] == []
    assert validate_recycling_items({"box": {"product": "Cartone"}, "other": {"note": "x"}})["missing_codes"] == ["box", "other"]


def test_codice_obbligatorio_segue_la_riga_compilata():
    html = wine_compliance_ui._recycle_rows({"bottle": {"product": "Vetro verde", "code": "GL 71"}})
    assert html.count('<span class="pill pill-muted recycleCodeNeeded">Codice obbligatorio</span>') == len(wine_compliance_ui.COMPONENTS)
    fonte = Path(wine_compliance_ui.__file__).read_text(encoding="utf-8")
    assert re.search(r"\.recycleCodeNeeded \{\{\s*display:none", fonte) and ".complianceRecycleCard:has(" in fonte


def test_la_nota_sullo_stile_non_sta_in_un_campo():
    fonte = Path(wine_compliance_ui.__file__).read_text(encoding="utf-8")
    frase = "Lo stile modifica solo la presentazione. La pagina resta senza pubblicità."
    assert fonte.count(frase) == 1 and f'value="{frase}"' not in fonte


# --- contrasto --------------------------------------------------------------------------------


def luce(colore):
    colore = {"white": "ffffff"}.get(colore, colore.lstrip("#"))
    r, g, b = (v / 12.92 if v <= .03928 else ((v + .055) / 1.055) ** 2.4 for v in (int(colore[i:i + 2], 16) / 255 for i in (0, 2, 4)))
    return .2126 * r + .7152 * g + .0722 * b


def test_i_cerchietti_si_leggono():
    fonte = Path(public.__file__).read_text(encoding="utf-8")
    (regola,) = re.findall(r"\.warningIcon \{\{(.*?)\}\}", fonte, re.S)
    chiaro, scuro = (luce(re.search(rf"(?<![-\w]){nome}:([^;]+);", regola)[1]) for nome in ("color", "background"))
    assert (max(chiaro, scuro) + .05) / (min(chiaro, scuro) + .05) >= 4.5


# --- richiesta di accesso ---------------------------------------------------------------------


@pytest.mark.parametrize("tipo", ["private", "horeca"])
def test_chi_deve_scrivere_trova_l_assistenza(stato, tipo):  # noqa: F811
    html = browser().get("/register-interest", params={"type": tipo}).text
    assert re.findall(r'<a [^>]*href="/support"[^>]*>([^<]*)</a>', html) == ["Scrivi all’assistenza"]


# --- Shield: codice sbagliato -----------------------------------------------------------------


@pytest.fixture
def shield(monkeypatch):
    monkeypatch.setattr(shield_admin, "admin", lambda _r: 9)
    monkeypatch.setattr(shield_admin, "require_csrf", lambda *_a: None)
    monkeypatch.setattr(shield_admin.admin_otp, "accept", lambda *_a: False)
    monkeypatch.setattr(shield_admin.admin_otp, "ready", lambda *_a: True)
    monkeypatch.setattr(shield_admin, "pg", lambda: pytest.fail("con un codice sbagliato non si apre il database"))
    monkeypatch.setattr("qrfacile_app.shield.wine.enabled", lambda: True)


@pytest.mark.parametrize("invio", [
    lambda: shield_admin.action(richiesta(), "11111111-1111-1111-1111-111111111111", "t", "close", "123456"),
    lambda: shield_admin.wine_review(richiesta(), "QA", "t", "impronta", "123456")], ids=["incidente", "etichetta"])
def test_un_codice_sbagliato_si_chiama_codice_sbagliato(shield, invio):
    with pytest.raises(HTTPException) as rifiuto:
        invio()
    assert rifiuto.value.status_code == 403
    pagina = senza_codice(error_pages.error_response(richiesta(), 403, rifiuto.value.detail).body.decode())
    assert "Codice sbagliato, scaduto o già usato." in pagina
    assert "Non hai accesso a questa pagina" not in pagina


def test_il_codice_per_approvare_l_etichetta_ha_un_titolo(shield, monkeypatch):
    monkeypatch.setattr(shield_admin, "pg", lambda: nullcontext(Archivio()))
    monkeypatch.setattr("qrfacile_app.shield.wine.candidate", lambda *_a: ({"pages": {"it": "a", "en": "b"}}, "impronta"))
    html = shield_admin.wine_review(richiesta(), "QA", "t", "", "").body.decode()
    assert re.search(r'<label>Codice del secondo fattore<input class="input" type="password" name="otp" required[^>]*></label>', html)


# --- parole semplici --------------------------------------------------------------------------


class Archivio:
    """Un finto database: ogni lettura riceve la risposta successiva."""

    def __init__(self, *risposte):
        self.risposte = list(risposte)

    def cursor(self, **_k):
        return nullcontext(self)

    def execute(self, *_a):
        pass

    def fetchall(self):
        return self.risposte.pop(0)

    fetchone = fetchall


def test_i_dati_dell_etichetta_parlano_italiano_e_non_negano_nulla(monkeypatch):
    """Dati vecchi solo in parte: si vedono quelli, e per il resto si va sempre al lotto."""
    monkeypatch.setattr(label_compliance_ui, "require_any_role", lambda *_a: {"id": 1, "role": "winery"})
    monkeypatch.setattr(label_compliance_ui, "require_label_permission", lambda *_a: None)
    monkeypatch.setattr(label_compliance_ui, "_cols", lambda _c, nome: {"label_id", "fat"} if nome == "label_nutrition" else set())
    monkeypatch.setattr(label_compliance_ui, "pg", lambda: nullcontext(Archivio(
        {"wine_id": 7, "winery_name": "Cantina", "wine_name": "Vino", "label_type": "front", "language": "it", "updated_at": UN_GIORNO}, {"fat": 0})))
    html = label_compliance_ui.label_compliance_page(richiesta(), 9).body.decode()
    testo = senza_codice(html)
    assert "Dati dell’etichetta #9" in testo and "Cantina · Vino · Fronte · Lingua: italiano · aggiornata il 29/12/2025 alle 10:30" in testo
    assert "Grassi 0 g" in testo and "Energia" not in testo and "Allergeni" not in testo
    assert html.count('href="/app/wine/7/compliance">Apri i dati obbligatori</a>') == 1
    assert not re.search(r"compliance|\blang\b|tipo front|\(label\)|Nessun", testo, re.I)


@pytest.mark.parametrize("modifica", [True, False])
def test_lo_storico_parla_italiano(monkeypatch, modifica):
    monkeypatch.setattr(label_history_ui, "require_any_role", lambda *_a: {"id": 1, "role": "winery"})
    monkeypatch.setattr(label_history_ui, "require_label_permission", lambda *_a: SimpleNamespace(can_edit=modifica))
    monkeypatch.setattr(label_history_ui, "pg", lambda: nullcontext(Archivio(
        {"winery_name": "Cantina", "wine_name": "Vino"}, [{"id": 4, "created_at": UN_GIORNO, "actor_user_id": None}])))
    html = label_history_ui.label_history_page(richiesta(), 9).body.decode()
    testo = senza_codice(html)
    assert "Versione #4" in testo and "29/12/2025 alle 10:30" in testo
    assert not re.search(r"snapshot|rollback|record|2025-12-29", testo, re.I)
    assert (">Ripristina</button>" in html) is modifica


def test_la_pagina_dell_immagine_parla_italiano(monkeypatch):
    monkeypatch.setattr(label_media_ui, "require_any_role", lambda *_a: {"id": 1, "role": "winery"})
    monkeypatch.setattr(label_media_ui, "require_label_permission",
                        lambda *_a: SimpleNamespace(can_media=True, label_id=9, winery_id=1, wine_id=7))
    monkeypatch.setattr(label_media_ui, "pg", lambda: nullcontext(Archivio(
        {"wine_id": 7, "winery_name": "Cantina", "wine_name": "Vino", "label_type": "front", "language": "it"})))
    testo = senza_codice(label_media_ui.label_image_page(richiesta(), 9).body.decode())
    assert "Cantina · Fronte · Lingua: italiano" in testo and "Miniatura" in testo
    assert not re.search(r"thumbnail|lang it|tipo front", testo, re.I)


def test_la_revisione_ai_mostra_data_e_rischio_leggibili(monkeypatch):
    monkeypatch.setattr(ai_review_ui, "require_any_role", lambda *_a: {"id": 1})
    monkeypatch.setattr(ai_review_ui, "csrf_input", lambda _r: "")
    monkeypatch.setattr(ai_review_ui, "list_pending_ai_reviews", lambda: [
        {"id": n, "created_at": datetime(2025, 12, 29, 9, 30, 15, 123456, tzinfo=timezone.utc), "risk_classification": rischio}
        for n, rischio in enumerate(("minimal", "limited", "high", "prohibited"), 1)])
    testo = senza_codice(ai_review_ui.ai_review_queue(richiesta()).body.decode())
    assert testo.count("29/12/2025 alle 10:30") == 4 and "2025-12-29" not in testo
    assert all(parola in testo for parola in ("Minimo", "Limitato", "Alto", "Vietato"))
    assert not re.search(r"minimal|limited|high|prohibited", testo)


def registro(monkeypatch):
    monkeypatch.setattr(ai_registry_ui, "require_any_role", lambda *_a: {"id": 1})
    monkeypatch.setattr(ai_registry_ui, "list_ai_systems", lambda: [{
        "system_key": "chiave<b>", "name": "Nome", "provider": "finto", "model": "m1", "risk_classification": "high", "status": "assessment"}])
    return ai_registry_ui.ai_system_registry_page(richiesta()).body.decode()


def test_il_registro_ai_parla_italiano_e_salva_gli_stessi_valori(monkeypatch):
    html = registro(monkeypatch)
    for campo, valori in {"risk_classification": {"minimal": "Minimo", "limited": "Limitato", "high": "Alto", "prohibited": "Vietato"},
                          "status": {"draft": "Bozza", "assessment": "In valutazione", "suspended": "Sospeso", "retired": "Ritirato"}}.items():
        scelta = re.search(rf'<select name="{campo}">(.*?)</select>', html)[1]
        assert dict(re.findall(r'<option value="(\w+)"[^>]*>([^<]+)</option>', scelta)) == valori
    assert re.search(r'<option value="limited" selected>', html) and re.search(r'<option value="draft" selected>', html)
    testo = senza_codice(html)
    assert not re.search(r"retention|training|auto-publish|workflow|\bassessment\b|\bdraft\b", testo, re.I)


def test_sul_telefono_ogni_cella_del_registro_dice_che_cos_e(monkeypatch):
    html = registro(monkeypatch)
    intestazioni = re.findall(r'<th role="columnheader">([^<]+)</th>', html)
    assert len(intestazioni) == 8 and re.findall(r'<td role="cell" data-label="([^"]+)">', html) == intestazioni
    assert "chiave&lt;b&gt;" in html and "chiave<b>" not in html


@pytest.mark.parametrize("quanti, frase", [(0, "Hai 0 biglietti pubblicati."), (1, "Hai 1 biglietto pubblicato."), (2, "Hai 2 biglietti pubblicati.")])
def test_un_biglietto_solo(monkeypatch, quanti, frase):
    monkeypatch.setattr(smartcard_sales, "access", lambda _uid: (None, quanti))
    monkeypatch.setattr(smartcard_sales, "waiting", lambda _uid: None)
    monkeypatch.setattr(business_card_ui, "form_token", lambda _r: "")
    monkeypatch.setattr(checkout_ui, "paypal_checkout_script", lambda: "")
    testo = senza_codice(smartcard_sales.panel(richiesta(), 1))
    assert frase in testo
    assert [p for p in ("9,90 €", "39,90 €", "69,90 €") if f"Paga {p}" in testo] == ["9,90 €", "39,90 €", "69,90 €"][quanti > 1:]


@pytest.mark.parametrize("pagina, nuove", [
    ("/wine", ("QR da scaricare", "Vedi i prezzi di Wine", "Elenco dei lotti", "File PNG, SVG, PDF e ZIP")),
    ("/pricing", ()),
    ("/quiz", ("Primi giorni di lavoro",)), ("/register-winery", ("Un’area semplice",))])
def test_le_vetrine_non_usano_parole_inglesi(stato, pagina, nuove):  # noqa: F811
    testo = senza_codice(browser().get(pagina).text)
    assert [parola for parola in nuove if parola not in testo] == []
    assert re.findall(r"\b(?:pricing|onboarding|export|dashboard)\b", testo, re.I) == []


def test_un_pacchetto_senza_descrizione_parla_italiano():
    assert "QR pronto da scaricare per la tipografia" in senza_codice(pricing_ui._extra_features({}))


# --- registrazione della cantina con un invito ------------------------------------------------


def accedi(html):
    return re.findall(r'href="(/login[^"]*)"', html)


@pytest.mark.parametrize("gia_usata", [{}, {"err": EMAIL_TAKEN, "field": "email"}], ids=["ho-gia-un-account", "email-usata"])
@pytest.mark.parametrize("coda", ["", "/"])
def test_un_invito_mai_aperto_qui_si_ritrova_dal_suo_indirizzo(stato, gia_usata, coda):  # noqa: F811
    """La ripresa funziona solo dove l'invito è stato aperto: altrove si torna al link che la persona ha chiesto."""
    chiesta = f"/app/invite/winery/accept/{LINK}"
    risposta = browser().get("/register-winery", params={"next": chiesta + coda, **gia_usata})
    assert set(accedi(risposta.text)) == {f"/login?next={chiesta}{coda}"}


@pytest.mark.parametrize("chiesta", [INVITO, f"/app/invite/winery/accept/{LINK}"])
def test_un_invito_gia_aperto_qui_si_riprende_senza_codice(aperto, chiesta):  # noqa: F811
    risposta = aperto("winery").get("/register-winery", params={"next": chiesta})
    assert set(accedi(risposta.text)) == {f"/login?next={INVITO}"}
