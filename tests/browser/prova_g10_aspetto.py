"""Ritocchi del giro 10: caselle, titoli dei campi, riquadri staccati, parole semplici e tabelle leggibili a 390 e 1280 px."""
from __future__ import annotations

import re

import pytest
from aiuti_etichette import (  # noqa: F401 - prepara e' una fixture
    Errori,
    entra,
    prepara,
)
from area_g9_aspetto_scatti import CAMPI, casella_accanto, foto
from passi_comuni2 import persona, tabella_commissioni
from playwright.sync_api import Error, expect
from prova_amministrazione import sblocco  # noqa: F401 - e' una fixture
from prova_link import azienda, modulo_link  # noqa: F401 - sono fixture

pytestmark = pytest.mark.area("g10_aspetto")
# Righe di testo dentro un elemento: una sola se tutte le parti stanno alla stessa altezza.
RIGHE = """e => { const r = document.createRange(); r.selectNodeContents(e);
  return new Set([...r.getClientRects()].filter(q => q.width > 1).map(q => Math.round(q.top))).size; }"""
# Spazio che avanza in un campo dopo aver scritto il testo piu' lungo con lo stesso carattere (20 px alla freccia).
AVANZA = """(campo, testo) => { const s = getComputedStyle(campo), prova = document.createElement('span');
  prova.textContent = testo;
  Object.assign(prova.style, {font: s.font, letterSpacing: s.letterSpacing, whiteSpace: 'pre', position: 'absolute'});
  document.body.append(prova); const largo = prova.getBoundingClientRect().width; prova.remove();
  return campo.clientWidth - parseFloat(s.paddingLeft) - parseFloat(s.paddingRight) - (campo.localName === 'select' ? 20 : 0) - largo; }"""

# I riquadri di piu' elementi letti in un solo istante: letti uno alla volta, una pagina che si sposta nel mezzo falsa la distanza.
RIQUADRI = """elementi => elementi.map(e => {
  if (!e.isConnected || !e.getClientRects().length) throw new Error('elemento non visibile: ' + e.outerHTML.slice(0, 200));
  const q = e.getBoundingClientRect(); return {x: q.x, y: q.y, width: q.width, height: q.height}; })"""


@pytest.fixture(scope="session", autouse=True)
def commissioni(dsn):
    tabella_commissioni(dsn)


def distanza(sopra, sotto) -> float:
    a, b = sopra.page.evaluate(RIQUADRI, [sopra.element_handle(), sotto.element_handle()])
    return b["y"] - a["y"] - a["height"]


def prova_g10_distanza_mentre_la_pagina_si_sposta(nav):
    """La misura usata qui sotto: due riquadri che si spostano insieme restano a 20 px, e uno nascosto non passa per buono."""
    page = nav.nuovo_contesto().new_page()
    page.set_content("""<body style="margin:0"><div id="tutto"><p id="a" style="margin:0;height:30px">A</p>
      <p id="b" style="margin:20px 0 0;height:30px">B</p><p id="c" style="display:none">C</p></div>
      <script>let n = 0; setInterval(() => { tutto.style.paddingTop = (n = (n + 7) % 300) + 'px'; }, 1);</script></body>""")
    misure = {round(distanza(page.locator("#a"), page.locator("#b")), 1) for _ in range(40)}
    assert misure == {20}
    for sopra, sotto in (("#a", "#c"), ("#c", "#b")):
        with pytest.raises(Error, match="non visibile"):
            distanza(page.locator(sopra), page.locator(sotto))


def prova_g10_casella_di_qr_link(nav, azienda):  # noqa: F811
    page = nav.page
    entra(nav, azienda)
    with Errori() as errori:
        foto(nav, errori, "business", "g10-link-condizioni", "/app/link")
    casella = page.locator("#link-accept")
    casella_accanto(casella)
    with nav.controllo("/app/link", "Accetto le condizioni", "la frase spunta la casella e il modulo si apre", "business"):
        page.get_by_text("Accetto le condizioni d'uso di QRFacile Link").click()
        expect(casella).to_be_checked()
        page.get_by_role("button", name="Accetto e continuo").click()
        expect(page.get_by_text("Condizioni accettate")).to_be_visible()


def prova_g10_invito_dello_studio(nav, db):
    page = nav.page
    entra(nav, persona(db, "studio"))
    with Errori() as errori:
        foto(nav, errori, "studio", "g10-area", "/studio")
        modulo = page.locator('form[action="/studio/invite"]')
        with errori.voce("titoli dei campi"):
            assert modulo.evaluate(CAMPI) == {"senza_titolo": [], "attaccati": 0}
        with errori.voce("pulsante su una riga"):
            assert modulo.get_by_role("button", name="Invita una cantina").evaluate(RIGHE) == 1
        with errori.voce("esempio dell'email intero"):
            campo = modulo.locator("[name=winery_email]")
            assert campo.evaluate(AVANZA, campo.get_attribute("placeholder")) >= 0
        for nome in ("mode", "recommended_pack"):
            with errori.voce(f"scelta {nome} intera"):
                scelta = modulo.locator(f"[name={nome}]")
                assert scelta.evaluate(AVANZA, scelta.evaluate("e => e.selectedOptions[0].text")) >= 0


def prova_g10_storico_e_tipografia(nav, cantina, prepara):  # noqa: F811
    page, dati = nav.page, prepara("completo")
    entra(nav, cantina)
    with Errori() as errori:
        page.goto(f"/app/wine/{dati['w']}/compliance-replays")
        page.get_by_role("button", name="Salva verifica corrente nello storico").click()
        page.get_by_role("link", name="Apri dettaglio").first.click()
        foto(nav, errori, "cantina", "g10-storico-dettaglio", aperti=True)
        riquadri = page.locator("main .card:has(> .h1)")
        with errori.voce("data italiana"):
            expect(riquadri.first).to_contain_text(re.compile(r"Data: \d\d/\d\d/\d{4} alle \d\d:\d\d"))
        with errori.voce("riquadri dello storico staccati"):
            assert distanza(riquadri.nth(0), riquadri.nth(1)) >= 10
        with errori.voce("Esporta JSON si riconosce"):
            expect(page.get_by_role("link", name="Esporta JSON", exact=True)).to_have_class("btn")
        foto(nav, errori, "cantina", "g10-tipografia-inviata", f"/app/print/send?slug={dati['slug']}&sent=1")
        with errori.voce("conferma della tipografia staccata"):
            assert distanza(page.locator(".note-ok"), page.locator("main .card:has(> .h1)")) >= 10


def prova_g10_dati_fattura(nav, cantina):
    entra(nav, cantina)
    with Errori() as errori:
        foto(nav, errori, "cantina", "g10-dati-fattura", "/app/billing-profile")
        with errori.voce("«Partita IVA» intera nella scelta"):
            assert nav.page.locator("#bp-customer_type").evaluate(AVANZA, "Azienda o professionista con Partita IVA") >= 0


def prova_g10_pagine_dell_admin(nav, db, cantina, sblocco):  # noqa: F811
    page = nav.page
    entra(nav, persona(db, "admin"))
    with Errori() as errori:
        foto(nav, errori, "admin", "g10-sblocchi", "/admin/override-requests")
        with errori.voce("parole degli sblocchi"):
            testo = page.locator("main").inner_text()
            assert "QR vino: 0" in testo and "QR link: 0" in testo
            assert not re.search(r"wine:|generic:|Compliance", testo)
        foto(nav, errori, "admin", "g10-paypal", "/admin/paypal-webhooks")
        with errori.voce("riquadri di PayPal staccati"):
            assert distanza(page.locator("main .note"), page.locator("main .card").first) >= 10
        page.goto(f"/admin/credits?q={cantina['id']}")
        with nav.controllo("/admin/credits", "Tipo credito", "si sceglie «QR link» e si salva quel tipo", "admin"):
            page.locator("select[name=credit_type]").select_option(label="QR link")
            page.locator("input[name=delta]").fill("2")
            page.locator("input[name=note]").fill("regalo per la fiera di primavera")
            page.get_by_role("button", name="Salva movimento").click()
            expect(page.locator(".note", has_text="Saldo attuale")).to_contain_text("QR link: 2")
            riga = db.execute("SELECT credit_type, delta FROM credit_ledger WHERE user_id=%s ORDER BY id DESC LIMIT 1", (cantina["id"],)).fetchone()
            assert (riga["credit_type"], riga["delta"]) == ("generic", 2)
        foto(nav, errori, "admin", "g10-crediti")
        with errori.voce("tabella dei crediti tutta visibile"):
            tabella = page.get_by_role("table")
            assert tabella.evaluate("t => t.parentElement.scrollWidth - t.parentElement.clientWidth") <= 1
            movimento = tabella.get_by_role("row").filter(has_text=cantina["email"])
            for parola in ("QR link", "+2", "Aggiunti a mano: regalo per la fiera di primavera"):
                expect(movimento).to_contain_text(parola)
            for cella in movimento.get_by_role("cell").all():
                area = cella.bounding_box()
                assert area["x"] >= 0 and area["x"] + area["width"] <= page.viewport_size["width"], cella.inner_text()


def prova_g10_demo_e_pagina_wine(nav):
    page = nav.page
    with Errori() as errori:
        foto(nav, errori, "visitatore", "g10-demo", "/demo/public-label")
        with errori.voce("pulsanti della demo staccati"):
            assert distanza(page.locator(".heroActions"), page.locator(".heroMedia")) >= 10
            aree = page.locator(".heroActions a").evaluate_all(RIQUADRI)
            for a, b in zip(aree, aree[1:]):
                stessa_riga = abs(a["y"] - b["y"]) < 2
                assert (b["x"] - a["x"] - a["width"] if stessa_riga else b["y"] - a["y"] - a["height"]) >= 8
        foto(nav, errori, "visitatore", "g10-wine", "/wine")
        with errori.voce("parole semplici in /wine"):
            assert "compliance" not in page.locator("main").inner_text().lower()


def prova_g10_prezzi_e_cornice_della_demo(nav):
    page = nav.page
    with Errori() as errori:
        foto(nav, errori, "visitatore", "g10-prezzi", "/pricing")
        with errori.voce("in evidenza la registrazione della cantina"):
            expect(page.locator(".topbar .btn-primary")).to_have_text("Registrati come Cantina")
        with nav.controllo("/pricing", "Registrati come Cantina", "si apre la registrazione della cantina", "visitatore"):
            page.locator(".topbar").get_by_role("link", name="Registrati come Cantina").click()
            expect(page).to_have_url(re.compile("/register-winery$"))
        page.goto("/static/demo/demo_label_front.svg")
        with errori.voce("scritte dentro la cornice della demo"):
            margine = page.evaluate("""() => { const c = document.querySelectorAll('rect')[1].getBBox();
              return Math.min(...[...document.querySelectorAll('text')].map(t => { const b = t.getBBox();
                return Math.min(b.x - c.x, c.x + c.width - b.x - b.width); })); }""")
            assert margine >= 16


def prova_g10_scheda_immagine_e_tipografia(nav, cantina, prepara):  # noqa: F811
    page, dati = nav.page, prepara("bozza")
    entra(nav, cantina)
    with Errori() as errori:
        foto(nav, errori, "cantina", "g10-scheda-bozza", f"/app/wine/{dati['w']}")
        pastiglie = page.locator(".wineComplianceIssueStatus")
        expect(pastiglie.first).to_be_visible()
        for pastiglia in pastiglie.all():
            with errori.voce("scritta dentro la pastiglia"):
                assert pastiglia.evaluate(RIGHE) == 1
                assert pastiglia.evaluate("""e => { const r = document.createRange(); r.selectNodeContents(e);
                  const t = r.getBoundingClientRect(), q = e.getBoundingClientRect(); return Math.min(t.left - q.left, q.right - t.right); }""") >= 6
        foto(nav, errori, "cantina", "g10-immagine", f"/app/label/{dati['l']}/image")
        with errori.voce("riquadri dell'immagine staccati"):
            assert distanza(page.locator(".h1 + .p"), page.locator("form.card")) >= 10
            anteprime = page.locator(".section > .h2")
            assert distanza(anteprime, page.locator(".section .card").first) >= 10
        foto(nav, errori, "cantina", "g10-tipografia-senza-qr", "/app/print/send")
        with errori.voce("pulsante della tipografia staccato"):
            assert distanza(page.locator("main .card > .p"), page.locator("main .card > .btn")) >= 10
        page.goto(f"/app/print/send?slug={dati['slug']}")
        with errori.voce("esempio della nota intero"):
            nota = page.locator("#print-note")
            assert nota.evaluate(AVANZA, nota.get_attribute("placeholder")) >= 0


def prova_g10_paese_della_fattura(nav, db, cantina):
    page = nav.page
    entra(nav, cantina)
    page.goto("/app/billing-profile")
    with nav.controllo("/app/billing-profile", "Paese", "si legge «Italia» e si salva IT; VIES è spiegato"):
        assert page.locator("#bp-country").evaluate("e => e.selectedOptions[0].text") == "Italia"
        expect(page.locator("main")).to_contain_text("VIES, l'archivio europeo delle Partite IVA")
        for nome, valore in {"name": "Cantina Colle", "vat_number": "12345678903", "address": "Via Inventata 1", "postcode": "82100",
                             "city": "Benevento", "province": "BN", "sdi": "ABC1234", "invoice_email": cantina["email"]}.items():
            page.locator(f"#bp-{nome}").fill(valore)
        page.get_by_role("button", name="Salva dati fattura").click()
        expect(page.get_by_text("Dati fattura salvati")).to_be_visible()
        assert db.execute("SELECT country FROM billing_profiles WHERE user_id=%s", (cantina["id"],)).fetchone()["country"] == "IT"
