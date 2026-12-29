"""Dati mancanti del vino: nessuna voce sparisce, ogni pagina conta come la pubblicazione, i visitatori non vedono testi nuovi."""
import html as entita
import json
import re
from decimal import Decimal

import pytest
from test_g4_accesso_vino_nuovo import mondo  # noqa: F401 - fixture condivisa
from test_g4_sola_vista import whole
from test_g9_verifica_dati import BUONO, CASI, scrivi

from qrfacile_app import dashboard_ui, public
from qrfacile_app.services.nutrition_validation import FIELDS, LABELS
from qrfacile_app.services.wine_compliance_engine import run_wine_compliance

TUTTE = ["nome vino", "cantina", "codice pagina", "ingredienti", "allergeni", "valori nutrizionali", "riciclabilità"]
VALORI = [LABELS[campo][:1].lower() + LABELS[campo][1:] for campo in FIELDS]
VUOTO = ("nessuno", "nessuno", "assente", "nessuno")
ELENCO = "Risultano ancora da completare:"
AGGIORNAMENTO, CHIUSA = "Informazioni in aggiornamento", "Etichetta non ancora pubblicata"


# ---------------------------------------------------------------- cruscotto


def voci(html):
    return re.search(r"Manca: ([^<]+)<", html)[1].split(", ")


def test_il_cruscotto_elenca_ogni_voce_mancante():
    assert voci(dashboard_ui._compliance_badge_html({"wine_id": 1})) == TUTTE
    con_errore = voci(dashboard_ui._compliance_badge_html({"wine_id": 1, "check_failed": True}))
    assert con_errore[:7] == TUTTE and "controllo dei dati non riuscito" in con_errore[7]


@pytest.mark.integration
def test_un_vino_senza_nome_e_senza_dati_nel_cruscotto(mondo):  # noqa: F811
    vino = mondo.vino(mondo.mia)
    mondo.db.execute("UPDATE qr_wines SET wine_name='' WHERE id=%s", (vino["id"],))
    assert voci(whole(mondo, mondo.mia["titolare"], "/app/dashboard?view=full")) == ["nome vino", *TUTTE[3:]]


# ---------------------------------------------------------------- report


@pytest.mark.parametrize("valori", [{"energy_kj": Decimal("312.5")}, {"energy_kcal": Decimal(75)}, {}])
def test_il_controllo_si_puo_sempre_scrivere_in_json(valori):
    rapporto = json.loads(json.dumps(run_wine_compliance({"nutrition": valori})))
    prova = next(r["evidence"] for r in rapporto["results"] if r["rule_id"] == "QRF-ELABEL-NUT-001")
    assert prova == {campo: str(valori[campo]) if campo in valori else None for campo in ("energy_kj", "energy_kcal")}


# ---------------------------------------------------------------- piano di correzione


@pytest.mark.integration
def test_il_piano_conta_come_la_pubblicazione(mondo):  # noqa: F811
    vino, chi, diversi = mondo.vino(mondo.mia), mondo.mia["titolare"], []
    for caso in [VUOTO, *CASI]:
        attesi = scrivi(mondo, vino, caso)
        pagina = whole(mondo, chi, f"/app/wine/{vino['id']}/compliance-advisor")
        numero = int(re.search(r"<span>Da correggere</span><b>(\d+)</b>", pagina)[1])
        righe = re.findall(r"caPriority blocking'>Da correggere</span>.*?data-title='Campo'>([^<]+)<", pagina, re.DOTALL)
        piano = mondo.apre(chi, f"/api/wines/{vino['id']}/compliance-advice").json()
        if (numero, righe, piano["priority_counts"]["BLOCKING"], piano["publishable"]) != (len(attesi), attesi, len(attesi), not attesi):
            diversi.append((caso, attesi, numero, righe, piano["publishable"]))
    assert not diversi, diversi


# ---------------------------------------------------------------- anteprima e pagina pubblica


def elenco(html):
    trovato = re.search(rf"{ELENCO}\s*<b>([^<]+)</b>", entita.unescape(html))
    return trovato[1].split(", ") if trovato else []


@pytest.mark.integration
def test_l_anteprima_elenca_tutti_i_valori_mancanti(mondo):  # noqa: F811
    vino, chi = mondo.vino(mondo.mia), mondo.mia["titolare"]
    indirizzi = f"/app/wine/{vino['id']}/preview", f"/preview/{vino['slug']}"
    for caso, attesi in ((VUOTO, ["ingredienti", "allergeni", *VALORI, "riciclabilità"]), ((*BUONO[:2], "assente", BUONO[3]), VALORI),
                         ((*BUONO[:2], "senza sale", BUONO[3]), ["sale"]), (BUONO, [])):
        scrivi(mondo, vino, caso)
        for indirizzo in indirizzi:
            assert elenco(whole(mondo, chi, indirizzo)) == attesi, (caso, indirizzo)
    scrivi(mondo, vino, VUOTO)
    inglese = whole(mondo, chi, f"{indirizzi[0]}?lang=en")
    assert ("energy kJ, energy kcal, fat, saturates, carbohydrates, sugars, protein, salt, recyclability") in inglese


# Dati, pagina gia' pubblicata con l'avviso di aggiornamento, pubblicazione accettata.
PUBBLICO = {
    "completi": (BUONO, False, True),
    "vuoti": (VUOTO, True, False),
    "senza ingredienti": (("nessuno", *BUONO[1:]), True, False),
    "senza valori": ((*BUONO[:2], "assente", BUONO[3]), True, False),
    "senza kcal": ((*BUONO[:2], "senza kcal", BUONO[3]), True, False),
    # Una bottiglia gia' stampata resta visibile, con l'avviso come per l'energia (dal giro 13); una nuova pubblicazione e' rifiutata.
    "senza sale": ((*BUONO[:2], "senza sale", BUONO[3]), True, False),
    "valori negativi": ((*BUONO[:2], "grassi negativi", BUONO[3]), True, False),
    "senza imballaggi": ((*BUONO[:3], "nessuno"), True, False),
}


@pytest.mark.integration
@pytest.mark.parametrize("dati", PUBBLICO)
def test_pagina_pubblica_e_pubblicazione_non_cambiano(mondo, dati):  # noqa: F811
    caso, avviso, accettata = PUBBLICO[dati]
    vino, chi = mondo.vino(mondo.mia), mondo.mia["titolare"]
    scrivi(mondo, vino, caso)
    indirizzo, stato = f"/e/{vino['slug']}", "SELECT status FROM qr_items WHERE id=%s"
    assert CHIUSA in mondo.client.get(indirizzo).text
    mondo.invia(chi, f"/app/wine/{vino['id']}/publish")
    assert (mondo.uno(stato, (vino["qr"],)) == "attiva") is accettata
    mondo.db.execute("UPDATE qr_items SET status='attiva' WHERE id=%s", (vino["qr"],))
    pagina = mondo.client.get(indirizzo)
    assert pagina.status_code == 200 and CHIUSA not in pagina.text
    assert (AGGIORNAMENTO in pagina.text) is avviso
    assert ELENCO not in entita.unescape(pagina.text) and "Dati obbligatori non ancora completi" not in pagina.text


def test_i_dati_che_decidono_la_pagina_pubblica_sono_gli_stessi():
    manca = public._label_missing
    assert manca("it", "", [], {}, []) == ["ingredienti", "allergeni", "energia kJ", "energia kcal", "riciclabilità"]
    assert manca("it", "Uva", ["solfiti"], {"energy_kj": 0, "energy_kcal": 0}, [{}]) == []
    buono = {"publishable": True}
    assert public._public_gate_allows("attiva", [], buono) is True
    for argomenti in (("bozza", [], buono), ("attiva", ["energia kJ"], buono), ("attiva", [], {"publishable": False})):
        assert public._public_gate_allows(*argomenti) is False


# ---------------------------------------------------------------- dati vecchi sull'etichetta


VECCHI = {
    "valori": ("label_nutrition(label_id bigint, energy_kj int, energy_kcal int)", "(%s,321,77)", "321 kJ / 77 kcal"),
    "riciclo": ("label_recycle_items(label_id bigint, component text, product text, code text)", "(%s,'Tappo','Sughero','FOR 51')", "FOR 51"),
}


@pytest.mark.integration
@pytest.mark.parametrize("tipo", VECCHI)
def test_dati_vecchi_parziali_rimandano_sempre_al_lotto(mondo, tipo):  # noqa: F811
    tabella, valori, scritto = VECCHI[tipo]
    vino = mondo.vino(mondo.mia)
    etichetta = mondo.etichetta(vino)
    mondo.db.execute(f"CREATE TABLE {tabella}")
    mondo.db.execute(f"INSERT INTO {tabella.split('(')[0]} VALUES {valori}", (etichetta,))
    html = whole(mondo, mondo.mia["titolare"], f"/app/label/{etichetta}/compliance")
    assert scritto in html and "Nessun" not in html
    assert f'href="/app/wine/{vino["id"]}/compliance">Apri i dati obbligatori' in html
