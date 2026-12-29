"""Il giro completo della grafica su una pagina pubblicata, uguale per ogni modulo e per ogni ruolo che la possiede."""
from __future__ import annotations

from urllib.parse import urlsplit

from ambiente import BASE
from area_g6_ruoli_ai import entrato, prova_gratuita, pubblicata
from grafica_comuni2 import confermate, fascia, grafica_applicata, scegli_grafica
from playwright.sync_api import expect
from prova_comuni2_grafica import APERTURA, APPLICA, APPLICATA, GRAFICA, RIPRENDI, RIPRISTINA, voce
from strumenti import leggi_file, scarica

RUOLI = ("studio", "collaboratore", "business", "admin")


def giro_della_grafica(nav, db, request, ruolo, modulo):
    page, account = nav.page, entrato(nav, db, ruolo)
    scheda, pagina, slug = pubblicata(nav, db, account, modulo, request)
    prova_gratuita(db, account)

    def pagina_del_qr():
        risposta = page.goto(f"{APERTURA[modulo]}{slug}")
        assert risposta.status == 200
        return risposta.text()

    segno = fascia(modulo, account)
    assert segno not in pagina_del_qr()

    page.goto(scheda)
    with nav.controllo(pagina, RIPRENDI, "prima di scegliere uno stile si parte dalla descrizione", ruolo, f"{voce(modulo)}?resume=1"):
        page.get_by_role("link", name=RIPRENDI, exact=True).click()
        expect(page).to_have_url(f"{BASE}/app/ai/{modulo}?resume=1")
        expect(page.get_by_role("button", name="Salva e genera tre proposte")).to_be_visible()
    grafica = scegli_grafica(db, account, modulo)
    page.goto(scheda)
    with nav.controllo(pagina, RIPRENDI, "si riapre la grafica scelta, pronta per questa pagina", ruolo, f"{voce(modulo)}?resume=1"):
        page.get_by_role("link", name=RIPRENDI, exact=True).click()
        expect(page).to_have_url(f"{BASE}/app/ai/{modulo}/prova#grafica")
        expect(page.locator("#grafica")).to_contain_text(slug)
        assert grafica_applicata(db, account) == []

    with nav.controllo(GRAFICA, APPLICA, f"{modulo}: grafica salvata per questa pagina con una sola conferma", ruolo):
        page.get_by_role("button", name=APPLICA, exact=True).click()
        expect(page.get_by_text(APPLICATA, exact=True)).to_be_visible()
        assert grafica_applicata(db, account) == [(modulo, slug, grafica)]
        conferma, = confermate(db, account)
        assert conferma.startswith(f"page:{modulo}:{slug}:")
        assert segno in pagina_del_qr()

    page.goto(f"/app/ai/{modulo}/prova")
    qr = "Scarica QR interno PNG" if modulo == "warehouse" else "Scarica QR PNG"
    with nav.controllo(GRAFICA, qr, f"{modulo}: file valido con il QR di questa pagina", ruolo):
        nome, dati = scarica(page, page.get_by_role("link", name=qr, exact=True))
        assert nome.endswith(".png")
        assert urlsplit(leggi_file(nav, nome, dati)).path == f"{APERTURA[modulo]}{slug}"

    with nav.controllo(GRAFICA, RIPRISTINA, f"{modulo}: torna la pagina di prima", ruolo):
        page.get_by_role("button", name=RIPRISTINA, exact=True).click()
        expect(page.get_by_role("button", name=APPLICA, exact=True)).to_be_visible()
        assert grafica_applicata(db, account) == []
        assert segno not in pagina_del_qr()
