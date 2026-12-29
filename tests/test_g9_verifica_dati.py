"""Verifica indipendente: ogni pagina del vino conta gli stessi dati mancanti che fermano la pubblicazione."""
import itertools
import random
import re

import pytest
from test_g4_accesso_vino_nuovo import mondo  # noqa: F401 - fixture condivisa
from test_g4_sola_vista import whole

pytestmark = pytest.mark.integration
DATI = ["Ingredienti", "Allergeni", "Valori nutrizionali", "Riciclabilità"]
CAMPI = "energy_kj,energy_kcal,fat,saturates,carbs,sugars,protein,salt"

INGREDIENTI = {
    "nessuno": ([], "", False), "senza nome": ([""], "", False), "soli spazi": (["  ", "\t"], " \n ", False), "nome tra vuoti": (["", "Uva"], "", True),
    "testo libero": ([], "Uva", True), "senza nome e testo": ([""], "Uva", True), "due": (["Uva", "Mosto"], "", True),
}
# righe degli allergeni, solfiti dichiarati nel lotto
ALLERGENI = {"nessuno": ([], False, False), "dichiarati assenti": (["Nessun allergene"], False, True), "solfiti nel lotto": ([], True, True), "scritto": (["Solfiti"], False, True)}
NUTRIZIONE = {
    "assente": (None, False), "tutti zero": ((0,) * 8, True), "completa": ((312, 75, 0, 0, 2, 1, 0, 0), True), "senza sale": ((312, 75, 0, 0, 2, 1, 0, None), False),
    "senza kcal": ((312, None, 0, 0, 2, 1, 0, 0), False), "energia negativa": ((-312, -75, 0, 0, 2, 1, 0, 0), False),
    "grassi negativi": ((312, 75, -1, 0, 2, 1, 0, 0), False), "incoerente": ((312, 900, 0, 0, 2, 1, 0, 0), True),
}
VETRO, VUOTO = ("bottle", "Vetro verde", "GL 71", ""), ("closure", "", "-", "")
IMBALLAGGI = {
    "nessuno": ([], False), "solo riga vuota": ([VUOTO], False), "vetro": ([VETRO], True), "vetro e riga vuota": ([VETRO, VUOTO], True),
    "tappo senza codice": ([VETRO, ("closure", "Sughero", "", "")], False), "sola nota": ([VETRO, ("closure", "", "", "da vedere")], False),
    "codice di altro materiale": ([("bottle", "Vetro verde", "PAP 20", "")], False), "codice proprio": ([("bottle", "Vetro verde", "XYZ 99", "")], True),
}
TUTTI = list(itertools.product(INGREDIENTI, ALLERGENI, NUTRIZIONE, IMBALLAGGI))
BUONO = ("due", "scritto", "completa", "vetro")
UNO_ALLA_VOLTA = [tuple(nome if i == n else buono for i, buono in enumerate(BUONO)) for n, casi in enumerate((INGREDIENTI, ALLERGENI, NUTRIZIONE, IMBALLAGGI)) for nome in casi]
CASI = list(dict.fromkeys(UNO_ALLA_VOLTA + random.Random(9).sample(TUTTI, 45)))


def scrivi(mondo, vino, caso):  # noqa: F811
    db, w = mondo.db, vino["id"]
    # Un valore puo' mancare da solo: lo schema di prova non lo permette.
    db.execute("ALTER TABLE wine_nutrition ALTER salt DROP NOT NULL")
    (nomi, libero, a), (allergeni, solfiti, b), (valori, c), (imballi, d) = (
        INGREDIENTI[caso[0]], ALLERGENI[caso[1]], NUTRIZIONE[caso[2]], IMBALLAGGI[caso[3]])
    for tabella in ("wine_ingredients", "wine_allergens", "wine_nutrition", "wine_recycle_items", "wine_meta", "wine_assets"):
        db.execute(f"DELETE FROM {tabella} WHERE wine_id=%s", (w,))
    db.execute("INSERT INTO wine_assets(wine_id,kind,img_thumb,updated_at) VALUES (%s,'front','x/thumb.webp',1)", (w,))
    db.execute("INSERT INTO wine_meta(wine_id,extra_ingredients) VALUES (%s,%s)", (w, libero))
    for nome in nomi:
        db.execute("INSERT INTO ingredients_master(name) VALUES (%s) ON CONFLICT DO NOTHING", (nome,))
        db.execute("INSERT INTO wine_ingredients(wine_id,ingredient_id) SELECT %s,id FROM ingredients_master WHERE name=%s", (w, nome))
    for nome in allergeni:
        db.execute("INSERT INTO wine_allergens(wine_id,custom_text) VALUES (%s,%s)", (w, nome))
    if valori:
        db.execute(f"INSERT INTO wine_nutrition(wine_id,{CAMPI}) VALUES (%s{',%s' * 8})", (w, *valori))
    for riga in imballi:
        db.execute("INSERT INTO wine_recycle_items(wine_id,component,product,code,note) VALUES (%s,%s,%s,%s,%s)", (w, *riga))
    db.execute("UPDATE qr_wines SET contains_sulfites=%s WHERE id=%s", (solfiti, w))
    db.execute("UPDATE qr_items SET status='bozza' WHERE id=%s", (vino["qr"],))
    return [nome for nome, presente in zip(DATI, (a, b, c, d), strict=True) if not presente]


def api(mondo, chi, vino):  # noqa: F811
    return mondo.apre(chi, f"/api/wines/{vino['id']}/compliance-report").json()["mandatory_missing"]


def letti(mondo, chi, vino):  # noqa: F811
    """Che cosa manca secondo ogni pagina."""
    w = vino["id"]
    base = f"/app/wine/{w}"
    cruscotto = whole(mondo, chi, "/app/dashboard?view=full")
    manca = re.search(r"Manca: ([^<]+)<", cruscotto)
    scheda = whole(mondo, chi, base)
    nella_scheda = re.search(r"<b>Dati mancanti:</b> ([^<]+)</div>", scheda)
    dati = whole(mondo, chi, f"{base}/compliance").split('class="complianceSummaryBox')[1]
    controllo = whole(mondo, chi, f"{base}/review").split("Stato:", 1)[1].split("Da verificare", 1)[0].split("Immagine fronte", 1)[0]
    rapporto = whole(mondo, chi, f"{base}/compliance-report")
    return {
        "cruscotto": manca[1].split(", ") if manca else [],
        "scheda": nella_scheda[1].split(", ") if nella_scheda else [],
        "riquadro della scheda": re.findall(r"error'>Da completare</span>\s*<div>\s*<b>([^<]+)</b>", scheda),
        "dati": re.findall(r'(?s)complianceStatusChip todo".*?<b>!</b>\s*([^<]+?)\s*<', dati),
        "controllo finale": re.findall(r"<li>(?:<a [^>]*>)?<b>([^<]+)</b>", controllo),
        "report": int(re.search(r"<span>Dati da completare</span><b>(\d+)</b>", rapporto)[1]),
    }


def test_ogni_pagina_conta_come_la_pubblicazione(mondo):  # noqa: F811
    vino, chi, diversi = mondo.vino(mondo.mia), mondo.mia["titolare"], []
    for caso in CASI:
        attesi = scrivi(mondo, vino, caso)
        pagine = letti(mondo, chi, vino)
        if caso[2] != "senza kcal":  # provato a parte, qui sotto
            pagine["api"] = api(mondo, chi, vino)
        for pagina, trovati in pagine.items():
            atteso = len(attesi) if pagina == "report" else [n.lower() for n in attesi] if pagina in ("cruscotto", "scheda") else attesi
            if trovati != atteso:
                diversi.append((caso, pagina, trovati, atteso))
        mondo.invia(chi, f"/app/wine/{vino['id']}/publish")
        stato = mondo.uno("SELECT status FROM qr_items WHERE id=%s", (vino["qr"],))
        if (stato == "attiva") is bool(attesi):
            diversi.append((caso, "pubblicazione", stato, attesi))
    assert not diversi, diversi


@pytest.mark.xfail(strict=True, raises=TypeError, reason="Con un solo valore energetico in una colonna NUMERIC il riepilogo non risponde (già così prima)")
def test_riepilogo_con_un_solo_valore_energetico(mondo):  # noqa: F811
    vino = mondo.vino(mondo.mia)
    scrivi(mondo, vino, ("due", "scritto", "senza kcal", "vetro"))
    assert api(mondo, mondo.mia["titolare"], vino) == ["Valori nutrizionali"]


PASSI = {"Ingredienti": "ingredienti", "Allergeni": "ingredienti", "Valori nutrizionali": "nutrizione", "Riciclabilità": "riciclabilita"}


def passi_da_fare(mondo, chi, vino):  # noqa: F811
    html = whole(mondo, chi, f"/app/wine/{vino['id']}/images")
    passi = re.findall(r'<a class="qrfWizardStep([^"]*)" href="[^"]*compliance#(\w+)"', html)
    assert len(passi) == 3
    return {passo for classi, passo in passi if "complete" not in classi}


NEGATIVI = ("energia negativa", "grassi negativi")


def test_i_passi_della_pagina_immagini_dicono_lo_stesso(mondo):  # noqa: F811
    vino, chi, diversi = mondo.vino(mondo.mia), mondo.mia["titolare"], []
    for caso in CASI:
        if caso[2] in NEGATIVI:
            continue
        attesi = {PASSI[n] for n in scrivi(mondo, vino, caso)}
        trovati = passi_da_fare(mondo, chi, vino)
        if trovati != attesi:
            diversi.append((caso, trovati, attesi))
    assert not diversi, diversi


@pytest.mark.xfail(strict=True, raises=AssertionError, reason="La pagina immagini segna completi i valori nutrizionali negativi (già così prima)")
@pytest.mark.parametrize("valori", NEGATIVI)
def test_valori_negativi_nella_pagina_immagini(mondo, valori):  # noqa: F811
    vino = mondo.vino(mondo.mia)
    scrivi(mondo, vino, ("due", "scritto", valori, "vetro"))
    trovati = passi_da_fare(mondo, mondo.mia["titolare"], vino)
    if trovati not in (set(), {"nutrizione"}):
        raise RuntimeError(trovati)
    assert trovati == {"nutrizione"}


def test_cruscotto_senza_doppioni_e_senza_vini_altrui(mondo):  # noqa: F811
    casi = [("due", *BUONO[1:]), ("nessuno", *BUONO[1:]), ("senza nome", *BUONO[1:]), ("nome tra vuoti", *BUONO[1:]), ("nessuno", "nessuno", "assente", "nessuno")]
    vini = [mondo.vino(mondo.mia, f"Mio {n}") for n in range(len(casi))]
    attesi = {str(v["id"]): scrivi(mondo, v, caso) for v, caso in zip(vini, casi, strict=True)}
    altrui = mondo.vino(mondo.altra, "Altrui")
    scrivi(mondo, altrui, BUONO)
    studio = mondo.persona("studio")
    mondo.collega(studio, mondo.mia)
    # Due etichette sullo stesso vino, una sola affidata allo studio; un vino e' affidato a un altro.
    altro = mondo.persona("studio")
    mondo.collega(altro, mondo.mia)
    mondo.etichetta(vini[0], studio)
    mondo.etichetta(vini[0], altro)
    mondo.etichetta(vini[1], altro)
    visti = {"titolare": (mondo.mia["titolare"], set(attesi)), "studio": (studio, set(attesi) - {str(vini[1]["id"])})}
    for chi, ids in visti.values():
        html = whole(mondo, chi, "/app/dashboard?view=full")
        pezzi = re.split(r'id="wine-(\d+)"', html)
        assert sorted(pezzi[1::2]) == sorted(ids) and "Altrui" not in html
        for numero, pezzo in zip(pezzi[1::2], pezzi[2::2], strict=True):
            manca = re.search(r"Manca: ([^<]+)<", pezzo)
            assert (manca[1].split(", ") if manca else []) == [n.lower() for n in attesi[numero]], numero
    assert set(re.findall(r'id="wine-(\d+)"', whole(mondo, mondo.altra["titolare"], "/app/dashboard?view=full"))) == {str(altrui["id"])}


def test_un_testo_con_codice_resta_testo(mondo):  # noqa: F811
    codice = "<img src=x onerror=prova>'\""
    vino, titolare = mondo.vino(mondo.mia, "Vino " + codice), mondo.mia["titolare"]
    scrivi(mondo, vino, ("nessuno", "nessuno", "grassi negativi", "nessuno"))
    db, w = mondo.db, vino["id"]
    db.execute("INSERT INTO ingredients_master(name) VALUES (%s)", (codice,))
    db.execute("INSERT INTO wine_ingredients(wine_id,ingredient_id) SELECT %s,id FROM ingredients_master WHERE name=%s", (w, codice))
    db.execute("INSERT INTO wine_allergens(wine_id,custom_text) VALUES (%s,%s)", (w, codice))
    db.execute("UPDATE wine_meta SET extra_ingredients=%s WHERE wine_id=%s", (codice, w))
    db.execute("INSERT INTO wine_recycle_items(wine_id,component,product,code,note) VALUES (%s,'bottle',%s,%s,%s)", (w, codice, codice, codice))
    guarda = mondo.persona("studio")
    mondo.collega(guarda, mondo.mia, modifica=False, crea=False)
    mondo.etichetta(vino, guarda, modifica=False)
    assert mondo.invia(titolare, f"/app/wine/{w}/compliance-replays").status_code == 303
    replay = mondo.uno("SELECT replay_id::text FROM wine_compliance_replays WHERE wine_id=%s", (w,))
    for chi in (titolare, guarda):
        for indirizzo in ("/app/dashboard?view=full", *(f"/app/wine/{w}{p}" for p in (
                "", "/compliance", "/review", "/review?err=dati_mancanti", "/complete", "/images", "/compliance-report", "/compliance-advisor", "/compliance-replays")),
                f"/app/compliance-replays/{replay}"):
            risposta = mondo.apre(chi, indirizzo)
            assert risposta.status_code in (200, 403), (chi["role"], indirizzo, risposta.status_code)
            assert chi is guarda or risposta.status_code == 200, indirizzo
            assert "<img src=x" not in risposta.text, (chi["role"], indirizzo)
