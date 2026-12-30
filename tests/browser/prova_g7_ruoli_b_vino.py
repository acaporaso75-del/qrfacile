"""Vino: controllo finale dalla scheda, spiegazioni del controllo e pulsanti di ingredienti e allergeni, per ogni ruolo."""
from __future__ import annotations

import pytest
from aiuti_etichette import CONTROLLO as TITOLO_CONTROLLO
from aiuti_etichette import collegamento_a, prepara  # noqa: F401 - prepara e' una fixture
from ambiente import BASE
from area_g7_ruoli_b_comuni import DEL_VINO, al_lavoro  # noqa: F401 - al_lavoro e' una fixture
from playwright.sync_api import expect
from prova_dati_immagini import aggiungi, ingredienti
from prova_g6_voci_vino import corregge

pytestmark = pytest.mark.area("g7_ruoli_b_vino")
SCHEDA, COMPILA, CONTROLLO = "/app/wine/…", "/app/wine/…/compliance", "/app/wine/…/review"
MOSTO, SOLFOROSA = "Mosto concentrato rettificato", "Anidride solforosa"


@pytest.mark.parametrize("ruolo", ["cantina", "admin"])
def prova_g7_vai_al_controllo_finale(nav, db, al_lavoro, ruolo):  # noqa: F811
    """Chi puo' pubblicare lo trova quando del vino manca solo il nome: prima di «Pubblica» c'e' il controllo."""
    dati, page = al_lavoro(ruolo, "foto"), nav.page
    db.execute("UPDATE qr_wines SET wine_name='' WHERE id=%s", (dati["w"],))
    page.goto(f"/app/wine/{dati['w']}")
    expect(page.locator("main").get_by_role("button", name="Pubblica", exact=True)).to_have_count(0)
    with nav.controllo(SCHEDA, "Vai al controllo finale", "si apre il controllo finale di questo vino", ruolo):
        collegamento_a(page, "Vai al controllo finale", f"/app/wine/{dati['w']}/review").click()
        expect(page).to_have_url(f"{BASE}/app/wine/{dati['w']}/review")
        expect(page.get_by_role("heading", name=TITOLO_CONTROLLO)).to_be_visible()


# Stato: comando che lo prepara sul vino completo, sezioni («» e' l'assistenza, per il nome) a cui portano le righe da premere
# e inizio di ogni riga. Una riga per dato: i due errori dei valori nutrizionali stanno insieme, ma si leggono entrambi.
SPIEGATI = {
    "nome-e-valori": (("UPDATE qr_wines SET wine_name='' WHERE id=%s",
                       "UPDATE wine_nutrition SET energy_kj=-5, fat=-1 WHERE wine_id=%s",
                       "UPDATE wine_recycle_items SET code='XYZ 99' WHERE wine_id=%s"), {"", "nutrizione", "riciclabilita"}, (
                           "Valori nutrizionali — Valore energetico negativo: Correggere i valori energetici. "
                           "Valori nutrizionali negativi: Correggere i campi indicati.",
                           "Nome del vino — ", "Possibile incoerenza tra kJ e kcal — ", "Codici personalizzati da verificare — ")),
    "codice-mancante": (("UPDATE wine_recycle_items SET code=NULL WHERE wine_id=%s",), {"riciclabilita"},
                        ("Riciclabilità — Codici ambientali incompleti: ",)),
}


@pytest.mark.parametrize("stato", list(SPIEGATI))
@pytest.mark.parametrize("ruolo", DEL_VINO)
def prova_g7_righe_spiegate_del_controllo(nav, db, al_lavoro, ruolo, stato):  # noqa: F811
    """Ogni riga con la spiegazione porta dove si corregge quel dato."""
    dati, page = al_lavoro(ruolo, "completo"), nav.page
    comandi, sezioni, attese = SPIEGATI[stato]
    for comando in comandi:
        db.execute(comando, (dati["w"],))
    scheda = f"/app/wine/{dati['w']}"
    page.goto(f"{scheda}/review")
    righe = page.locator("main .card ul li > a")
    expect(righe).to_have_count(len(attese))
    voci = [(" ".join(r.inner_text().split()), r.get_attribute("href")) for r in righe.all()]
    for (elemento, _), attesa in zip(voci, attese, strict=True):
        assert elemento.startswith(attesa), (elemento, attesa)
    assert {href.partition("#")[2] for _, href in voci} == sezioni
    assert [href for _, href in voci if "#" not in href] == ["/support"] * ("" in sezioni)
    for numero, (elemento, href) in enumerate(voci):
        assert all(elemento.partition(" — ")), elemento
        with nav.controllo(CONTROLLO, elemento, f"si apre {href}", ruolo):
            page.goto(f"{scheda}/review")
            righe.nth(numero).click()
            if href == "/support":
                expect(page).to_have_url(f"{BASE}/support")
                expect(page.get_by_role("heading", name="Supporto e assistenza", level=1)).to_be_visible()
            else:
                corregge(page, dati, href)


@pytest.mark.parametrize("ruolo", DEL_VINO)
def prova_g7_pulsanti_di_ogni_voce(nav, db, al_lavoro, ruolo):  # noqa: F811
    """Tre ingredienti e due allergeni: ogni pulsante agisce solo sulla voce che nomina."""
    dati, page = al_lavoro(ruolo, "bozza"), nav.page
    w = dati["w"]
    page.goto(f"/app/wine/{w}/compliance")
    aggiungi(page, "allergene", "Latte", "Uova")
    aggiungi(page, "ingrediente", "Uva", SOLFOROSA, MOSTO)

    def allergeni():
        return {r["nome"] for r in db.execute("""SELECT COALESCE(m.name, a.custom_text) AS nome FROM wine_allergens a
                                                 LEFT JOIN allergens_master m ON m.id=a.allergen_id WHERE a.wine_id=%s""", (w,))}

    for elemento, avviso, ordine in (
        (f"Sposta su {MOSTO}", "Ordine aggiornato", ["Uva", MOSTO, SOLFOROSA]),
        (f"Sposta giù {MOSTO}", "Ordine aggiornato", ["Uva", SOLFOROSA, MOSTO]),
        (f"Sposta giù {SOLFOROSA}", "Ordine aggiornato", ["Uva", MOSTO, SOLFOROSA]),
        (f"Rimuovi {MOSTO}", "Ingrediente rimosso", ["Uva", SOLFOROSA]),
        ("Rimuovi Uva", "Ingrediente rimosso", [SOLFOROSA]),
    ):
        with nav.controllo(COMPILA, elemento, "cambia solo la voce scelta e resta salvato", ruolo):
            page.get_by_role("button", name=elemento, exact=True).click()
            expect(page.locator("#ingredienti ol .complianceChip")).to_have_text(ordine)
            expect(page.locator("#page-message")).to_contain_text(avviso)
            assert ingredienti(db, w) == ordine
    for elemento, restano in (("Rimuovi Uova", {"Latte"}), ("Rimuovi Latte", set())):
        with nav.controllo(COMPILA, elemento, "si toglie solo l'allergene scelto", ruolo):
            page.get_by_role("button", name=elemento, exact=True).click()
            expect(page.locator("#page-message")).to_contain_text("Allergene rimosso")
            expect(page.get_by_role("button", name=elemento, exact=True)).to_have_count(0)
            assert allergeni() == restano and ingredienti(db, w) == [SOLFOROSA]
