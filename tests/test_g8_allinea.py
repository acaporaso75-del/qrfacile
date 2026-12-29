"""«Apri QRFacile Wine» al posto di «Accedi»: ogni ruolo arriva in una pagina valida senza creare nulla, e un invito non finisce mai nei link."""
from __future__ import annotations

import ast
import re
import sys
from contextlib import nullcontext
from types import SimpleNamespace

import pytest
from fastapi import FastAPI

from qrfacile_app import invitations_ui, winery_register_routes
from qrfacile_app.auth_routes import EMAIL_TAKEN
from qrfacile_app.modules import account
from tests.test_button_matrix import CON_ACCESSO, SHA_PROVA, TUTTI_DENTRO, matrice, vera  # noqa: F401 - fixture comprese
from tests.test_g6_sito_accesso import AREA, AREE, browser, stato, utente  # noqa: F401 - fixture compresa
from tests.test_g8_accesso import INVITO, LINK, aperto  # noqa: F401 - fixture compresa
from tests.test_g8_matrice import clic, premi

ATTIVA, APRI = "/app/modules/wine/activate", "Apri QRFacile Wine"
TUTTI = ["visitatore", *TUTTI_DENTRO]
CON_LINK = {"winery": f"/app/invite/winery/accept/{LINK}", "studio": f"/app/invite/studio/accept/{LINK}"}


def indirizzi(html, testo):
    return [h for h, t in re.findall(r"""<a\b[^>]*?href=["']([^"']*)["'][^>]*>\s*(.*?)\s*</a>""", html, re.S) if t == testo]


# --- dove si arriva ---------------------------------------------------------------------------


@pytest.fixture
def archivio(monkeypatch):
    """Il database delle cantine: dice se la persona ne ha una e ricorda ogni scrittura."""
    archivio = SimpleNamespace(cantine=0, scritture=[], richieste=[])

    class Cursore:
        def execute(self, sql, *_a):
            archivio.richieste.append(sql)
            if not re.match(r"\s*SELECT\b", sql) or "advisory" in sql:
                archivio.scritture.append(sql)

        def fetchone(self):
            return ({"id": 1} if archivio.cantine else None) if "FROM wineries" in archivio.richieste[-1] else {"name": "Podere Prova"}

    connessione = SimpleNamespace(cursor=lambda **_k: nullcontext(Cursore()), commit=lambda: archivio.scritture.append("commit"), rollback=lambda: None)
    monkeypatch.setattr(account, "pg", lambda: nullcontext(connessione))
    monkeypatch.setattr(account, "has_link_acceptance", lambda *_a: False)
    return archivio


@pytest.mark.parametrize("ruolo", AREE)
def test_chi_e_entrato_arriva_ai_vini_o_li_puo_attivare(stato, archivio, ruolo):  # noqa: F811
    stato.utente = utente(ruolo)
    for via in (ATTIVA, f"/login?next={ATTIVA}"):
        client = browser("buona")
        risposta = client.get(via)
        if via != ATTIVA:
            assert (risposta.status_code, risposta.headers["location"]) == (303, ATTIVA)
            risposta = client.get(ATTIVA)
        if ruolo == "business":
            assert risposta.status_code == 200 and f'method="post" action="{ATTIVA}"' in risposta.text and "Attiva QRFacile Wine" in risposta.text
        else:
            assert (risposta.status_code, risposta.headers["location"]) == (303, "/app/dashboard")
    assert archivio.scritture == []


@pytest.mark.parametrize("sessione, fine", [("", ""), ("scaduta", "&expired=1")])
def test_il_visitatore_entra_e_poi_va_ai_vini(stato, archivio, sessione, fine):  # noqa: F811
    client = browser(sessione)
    risposta = client.get(ATTIVA)
    assert (risposta.status_code, risposta.headers["location"]) == (303, f"/login?next={ATTIVA}{fine}")
    assert f'name="next" value="{ATTIVA}"' in client.get(risposta.headers["location"]).text
    assert archivio.richieste == []


@pytest.mark.parametrize("ruolo", ["winery", "studio", "collaborator", "business"])
def test_prima_si_verifica_l_email(stato, archivio, ruolo):  # noqa: F811
    stato.utente = utente(ruolo, email_verified=0)
    assert browser("buona").get(ATTIVA).headers["location"].startswith("/verify-email-required")
    assert archivio.richieste == []


# --- pagine -----------------------------------------------------------------------------------


@pytest.mark.parametrize("ruolo", ["visitatore", *AREE])
def test_la_pagina_wine_e_uguale_per_tutti(stato, ruolo):  # noqa: F811
    fuori = browser().get("/wine")
    stato.utente = None if ruolo == "visitatore" else utente(ruolo)
    risposta = browser("" if ruolo == "visitatore" else "buona").get("/wine")
    assert risposta.text == fuori.text and indirizzi(risposta.text, APRI) == [ATTIVA] * 4
    assert not re.search(r"""href=["']/login["'?]""", risposta.text) and AREA not in risposta.text
    assert risposta.headers["vary"] == "Cookie"
    assert risposta.headers.get("cache-control") == (None if ruolo == "visitatore" else "private, no-store")


# --- registrazione della cantina --------------------------------------------------------------


@pytest.mark.parametrize("prossima, arrivo", [
    ("", ATTIVA), ("/app/billing?da=1", "/login?next=/app/billing%3Fda%3D1"),
    *((x, ATTIVA) for x in ("https://altrove.example.test/", "//altrove.example.test", "javascript:alert(1)")),
])
def test_chi_ha_gia_un_account_va_dove_voleva(stato, prossima, arrivo):  # noqa: F811
    html = browser().get("/register-winery", params={"next": prossima} if prossima else {}).text
    assert indirizzi(html, "Accedi") == indirizzi(html, "Ho già un account") == [arrivo]
    assert "altrove" not in "".join(re.findall(r"""href=["']([^"']*)""", html)) and 'href="javascript' not in html


@pytest.mark.parametrize("conosciuto", [True, False])
@pytest.mark.parametrize("prossima", [INVITO, CON_LINK["winery"]])
def test_con_un_invito_i_link_portano_dove_si_ritrova(aperto, conosciuto, prossima):  # noqa: F811
    client = aperto("winery")
    if not conosciuto:
        client.cookies.delete(invitations_ui.RESUME_COOKIE)
    risposta = client.get("/register-winery", params={"next": prossima})
    assert risposta.status_code == 200 and risposta.headers["cache-control"] == "no-store"
    # La ripresa trova l'invito solo nel browser che lo ha aperto: altrove si torna all'indirizzo chiesto, e solo da «Accedi».
    arrivo = INVITO if conosciuto else prossima
    assert indirizzi(risposta.text, "Accedi") == indirizzi(risposta.text, "Ho già un account") == [f"/login?next={arrivo}"]
    altri = [x for x in re.findall(r"""(?:href|src|action)=["']([^"']*)""", risposta.text) if x != f"/login?next={arrivo}"]
    assert LINK not in "".join(altri) and (LINK in arrivo) is (not conosciuto and prossima != INVITO)
    assert "/register-studio" not in risposta.text  # con un invito non si propone l'altro account


def test_con_un_invito_per_lo_studio_non_si_registra_una_cantina(aperto):  # noqa: F811
    for prossima in (INVITO, CON_LINK["studio"]):
        risposta = aperto("studio").get("/register-winery", params={"next": prossima})
        assert (risposta.status_code, risposta.headers["location"]) == (303, f"/register-studio?next={INVITO}")


@pytest.mark.parametrize("prossima, arrivo", [("", ATTIVA), ("/app/billing", "/app/billing"), (INVITO, INVITO), (CON_LINK["winery"], INVITO)])
def test_con_l_email_gia_usata_resta_un_solo_accesso(aperto, prossima, arrivo):  # noqa: F811
    html = aperto("winery").get("/register-winery", params={"err": EMAIL_TAKEN, "field": "email", "next": prossima}).text
    assert indirizzi(html, "Accedi") == [f"/login?next={arrivo}"] and indirizzi(html, "Ho già un account") == []
    assert LINK not in "".join(re.findall(r"""href=["']([^"']*)""", html))


def test_un_codice_vecchio_nell_indirizzo_non_passa_nei_link(stato, monkeypatch):  # noqa: F811
    monkeypatch.setattr(winery_register_routes, "_invite_get", lambda *_a: None)
    monkeypatch.setattr(winery_register_routes, "pg", lambda: nullcontext(SimpleNamespace(cursor=lambda **_k: nullcontext(None))))
    html = browser().get("/register-winery", params={"invite": LINK}).text
    assert indirizzi(html, "Ho già un account") == [ATTIVA]
    assert LINK not in "".join(re.findall(r"""href=["']([^"']*)""", html))


# --- matrice: che cosa lo script legge nel codice -----------------------------------------------


def test_le_voci_nuove_hanno_i_ruoli_e_le_pagine_giuste(vera):  # noqa: F811
    voci = [e for e in vera["elementi"] if e["in_uso"] == "si" and e["destinazione"] == ATTIVA and e["metodo"] == "GET"]
    assert sorted((e["file"].rsplit("/", 1)[1], e["numero_pagine"]) for e in voci) == [
        ("ai_studio.py", 2), ("landing_routes.py", 1), ("landing_routes.py", 1), ("showcase.py", 1), ("showcase.py", 1),
        ("wine.html", 1), ("wine.html", 1), ("winery_register_routes.py", 1), ("winery_register_routes.py", 1)]
    assert all(e["ruoli"] == TUTTI for e in voci)
    menu = {e["destinazione"]: e["ruoli"] for e in vera["elementi"] if e["file"].endswith("ai_studio.py") and e["funzione"] == "page" and e["testo"] == "{v[0]}"}
    altri = ("link", "marketing", "vcard", "menu", "events", "quiz", "warehouse")
    assert menu == {ATTIVA: TUTTI, **{f"/ai-demo/{k}": TUTTI for k in altri}, **{f"/app/ai/{k}": TUTTI_DENTRO for k in altri}}
    assert not [f for f in vera["frammenti_non_letti"] if f["file"].endswith(("ai_studio.py", "showcase.py"))]
    (attiva,) = [e for e in vera["elementi"] if e["testo"] == "Attiva Wine" and e["metodo"] == "POST"]
    assert attiva["ruoli"] == ["business"] and set(CON_ACCESSO).isdisjoint(attiva["ruoli"])


NEGOZIO = '''
from fastapi import APIRouter

router = APIRouter()
VOCI = {"vino": ("Vino", "/vino"), "menu": ("Menu", "/menu"), "quiz": ("Quiz", "/quiz")}
def leggi(n): ...


@router.get("/")
def casa(quale: str = ""):
    fuori = []
    for chiave, (nome, via) in VOCI.items():
        if chiave == "vino":
            fuori.append(f'<p class="uno"><a class="u" href="{via}">Solo {nome}</a></p>')
        elif chiave != "menu":
            fuori.append(f'<p class="resto"><a class="r" href="{via}">Resto {nome}</a></p>')
        if chiave in ("menu", "quiz"):
            fuori.append(f'<p class="due"><a class="d" href="{via}">Due {nome}</a></p>')
        if chiave == quale:
            fuori.append(f'<p class="scelta"><a class="s" href="{via}">Scelta {nome}</a></p>')
    return "".join(fuori)


@router.get("/cambiata")
def cambiata():
    fuori = []
    for chiave, (nome, via) in VOCI.items():
        chiave = leggi(chiave)
        if chiave == "vino":
            fuori.append(f'<p class="cambiata"><a class="c" href="{via}">Cambiata {nome}</a></p>')
    return "".join(fuori)


@router.get("/barra")
def barra(quale: str = ""):
    return "<nav>" + "".join(
        ('<a class="v" href="/vino"' if k == "vino" else f'<a class="a" href="/altri/{k}"')
        + (' aria-current="page"' if k == quale else "") + f">{v[0]}</a>" for k, v in VOCI.items()) + "</nav>"


@router.get("/dubbia")
def dubbia(quale: str = ""):
    return ('<a href="/vino"' if quale else f'<b title="{quale}"') + f">Dubbia</a>"


@router.get("/vino")
def vino(): ...
@router.get("/menu")
def menu(): ...
@router.get("/quiz")
def quiz(): ...
@router.get("/altri/{k}")
def altri(k: str): ...
'''


@pytest.fixture(scope="module")
def negozio(matrice, tmp_path_factory):  # noqa: F811
    radice = tmp_path_factory.mktemp("allinea")
    (radice / "finto_negozio").mkdir()
    (radice / "tests").mkdir()
    (radice / "finto_negozio/__init__.py").write_text("", encoding="utf-8")
    (radice / "finto_negozio/pagine.py").write_text(NEGOZIO, encoding="utf-8")
    sys.path.insert(0, str(radice))
    try:
        from finto_negozio.pagine import router

        app = FastAPI()
        app.include_router(router)
        return matrice.costruisci(radice, matrice.Progetto.da_cartella(radice, "finto_negozio"), matrice.rotte_app(app), sha=SHA_PROVA)
    finally:
        sys.path.remove(str(radice))


def vie(dati, inizio):
    return sorted(e["destinazione"] for e in dati["elementi"] if e["testo"].startswith(inizio))


def test_una_condizione_sulla_variabile_del_ciclo_sceglie_i_giri(negozio):
    assert vie(negozio, "Solo ") == ["/vino"] and vie(negozio, "Resto ") == ["/quiz"] and vie(negozio, "Due ") == ["/menu", "/quiz"]
    # se il confronto non e' con un testo scritto, o il ciclo cambia la variabile, non si toglie nessun giro
    assert vie(negozio, "Scelta ") == vie(negozio, "Cambiata ") == ["/menu", "/quiz", "/vino"]


def test_un_tag_cominciato_in_due_modi_da_due_voci(negozio):
    voci = [e["destinazione"] for e in negozio["elementi"] if e["pagine"] == ["/barra"]]
    assert sorted(voci) == ["/altri/menu", "/altri/quiz", "/vino"]
    # quando uno dei due modi non e' un link non si indovina: resta segnalato
    assert [f["motivo"] for f in negozio["frammenti_non_letti"]] == ["tag spezzato fra piu' stringhe"]
    assert not [e for e in negozio["elementi"] if e["pagine"] == ["/dubbia"] and e["destinazione"]]


@pytest.mark.parametrize("nome, via, classe, giusta", [
    ("Vino", "/vino", "v", True), ("Menu", "/altri/menu", "a", True),
    ("Vino", "/altri/menu", "a", False), ("Menu", "/vino", "v", False),  # il nome di un'altra voce
    ("Vino", "/menu", "v", False), ("Vino", "/vino", "a", False),  # altra destinazione, altro posto
])
def test_un_clic_nel_menu_vale_solo_per_la_sua_voce(matrice, negozio, nome, via, classe, giusta):  # noqa: F811
    voci, scarti = premi(matrice, negozio, clic("/barra", nome, f"GET {via}", (("nav", []), ("a", [classe]))), [(f"GET {via}", 200, "")], ruolo="visitatore")
    assert (len(voci), len(scarti)) == ((1, 0) if giusta else (0, 1)), (voci, scarti)


TESTATA = ({"tag": "div", "id": "", "classi": ["alto"]},)


@pytest.mark.parametrize("visto, scritta, intere, resta", [
    (["btn"], [], True, ["alto"]),  # l'altra e' <a href> senza classi: non e' lei
    (["btn"], ["cta"], True, ["alto"]),
    (["btn"], [], False, ["alto", "altra"]),  # le sue classi non si leggono tutte: resta il dubbio
    (["btn"], ["btn"], True, ["alto", "altra"]),  # stesse classi: potrebbe essere lei
    (["btn", "nuova"], [], True, ["alto", "altra"]),  # nessuna delle due sta proprio li'
])
def test_fra_due_link_uguali_decidono_le_classi_scritte_per_intero(matrice, visto, scritta, intere, resta):  # noqa: F811
    """L'«Accedi» in testata e quello accanto all'errore sull'email hanno lo stesso testo e lo stesso indirizzo."""
    def voce(nome, classi, intere, sopra):
        return ({"testo": nome, "_posti": [{"tag": "a", "id": "", "classi": classi, "intere": intere, "sopra": list(sopra)}]}, matrice.CERTO, matrice.CERTO)

    premuto = {"posizione": [*TESTATA, {"tag": "a", "id": "", "classi": visto}]}
    candidate = [voce("alto", ["btn"], True, TESTATA), voce("altra", scritta, intere, ())]
    if "cta" in scritta:  # la esclude gia' la posizione: una classe scritta deve esserci
        assert not matrice.confronta_posto(candidate[1][0], premuto, set())
    assert [c[0]["testo"] for c in matrice._per_posto(candidate, premuto, set())] == resta


@pytest.mark.parametrize("condizione, servita", [
    ('MOTORE != "chromium"', False), ('MOTORE == "chromium"', True), ('MOTORE == "firefox"', True), ('MOTORE != "webkit"', True), ('not MOTORE', True)])
def test_un_aiuto_per_gli_altri_motori_non_riguarda_chromium(matrice, condizione, servita):  # noqa: F811
    """Il doppio clic trattiene le risposte solo in Firefox e WebKit: in Chromium risponde l'app."""
    prove = matrice.Prove({"p": f'''
def trattenuto(page, pulsante):
    page.route(BASE + "/paga", lambda r: r.fulfill(body="finta"))
    pulsante.click()

def doppio(page, pulsante):
    if {condizione}:
        trattenuto(page, pulsante)
        return
    pulsante.dblclick()

def prova_doppia(nav, page):
    with nav.controllo("/prezzi", "Compra", "una volta sola"):
        doppio(page, page.get_by_role("button", name="Compra"))
        expect(page).to_have_url("x")
'''})
    (blocco,) = [x for x in ast.walk(prove.funzioni["prova_doppia"][0]) if isinstance(x, ast.With)]
    assert prove.servita_dalla_prova(blocco) is servita
