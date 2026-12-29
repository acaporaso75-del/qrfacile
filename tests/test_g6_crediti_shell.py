"""Menu e saldi: una sola connessione per pagina, le stesse voci e gli stessi saldi di prima per ogni ruolo."""
from __future__ import annotations

import re

import psycopg
import pytest
from psycopg.rows import dict_row

from qrfacile_app import auth_core, gs1_ui, ui_shell
from qrfacile_app import db as app_db
from qrfacile_app.modules import switches
from tests.test_vertical_modules_migration import _database_url

CREA = ["/app/new-wine-master", "/app/new-wine"]
STUDIO = ["/studio", "/studio/settings", "/studio/commissions"]


def vino(*altre, crea=True):
    return ["/app/start", "/app/dashboard", *(CREA if crea else []), "/app/link", "/app/billing", *altre]


ADMIN = vino("/admin", "/admin/legacy", "/admin/override-requests", "/admin/payouts")
CANTINA = vino("/app/winery/settings", "/app/winery/logo")
AZIENDA = ["/app/start", "/app/link", "/app/billing", "/app/billing-profile"]
# ruolo, email, voci del menu, saldi mostrati. I collaboratori arrivano al menu col ruolo «studio».
CASI = [
    pytest.param("winery", "cantina@example.test", CANTINA, ["7", "2"], id="cantina"),
    pytest.param("admin", "admin@example.test", ADMIN, ["0", "0"], id="admin"),
    pytest.param("business", "azienda@example.test", AZIENDA, ["4"], id="azienda"),
    pytest.param("studio", "Crea@example.test", vino(*STUDIO), ["5", "1"], id="studio-che-crea"),
    pytest.param("studio", "guarda@example.test", vino(*STUDIO, crea=False), ["3", "0"], id="studio-sola-vista"),
    pytest.param("studio", "collaboratore@example.test", vino(*STUDIO, crea=False), ["0", "0"], id="collaboratore-scollegato"),
    pytest.param("studio", "ignota@example.test", vino(*STUDIO), ["0", "0"], id="email-sconosciuta"),
]


@pytest.fixture
def base(monkeypatch):
    """Database vero e usa e getta; ``aperte`` elenca le connessioni chieste dall'app."""
    url = _database_url()
    with psycopg.connect(url, autocommit=True) as conn:
        conn.execute("DROP SCHEMA public CASCADE")
        conn.execute("CREATE SCHEMA public")
        conn.execute("""
            CREATE TABLE users (id bigint PRIMARY KEY, email text);
            CREATE TABLE wineries (id bigint PRIMARY KEY, name text);
            CREATE TABLE studio_clients (studio_user_id bigint, winery_id bigint, can_view bool, can_create bool);
            CREATE TABLE credit_ledger (user_id bigint, credit_type text, delta int);
            CREATE VIEW available_credit_ledger AS SELECT * FROM credit_ledger;
            INSERT INTO users VALUES (1,'cantina@example.test'),(2,'admin@example.test'),(3,'azienda@example.test'),
              (4,'crea@example.test'),(5,'guarda@example.test'),(6,'collaboratore@example.test');
            INSERT INTO wineries VALUES (10,'zeta'),(11,'Alfa'),(12,'Mai');
            INSERT INTO studio_clients VALUES (4,10,true,true),(4,11,true,true),(4,12,true,false),(5,10,true,false),(5,11,false,true);
            INSERT INTO credit_ledger VALUES (1,'wine',9),(1,'wine',-2),(1,'generic',2),(3,'generic',4),
              (4,'wine',5),(4,'generic',1),(5,'wine',3);
        """)
        aperte = []

        def pg():
            aperte.append(1)
            return psycopg.connect(url, row_factory=dict_row)

        for modulo in (app_db, auth_core, gs1_ui):
            monkeypatch.setattr(modulo, "pg", pg)
        monkeypatch.setattr(switches, "is_enabled", lambda key: key == "link")
        conn.aperte = aperte
        yield conn


def pagina(ruolo, email, credits=None):
    return ui_shell.page(title="T", subtitle="S", body_html="", user_email=email, role=ruolo, credits=credits)


def voci(html):
    return re.findall(r'<a href="([^"]+)" class="navItem">', html)


def saldi(html):
    return re.findall(r"<b>([^<]*)</b>", html.split('class="sidebarCredits"')[1].split('class="sidebarUser"')[0])


@pytest.mark.integration
@pytest.mark.parametrize("ruolo,email,attese,crediti", CASI)
def test_menu_e_saldi_restano_quelli(base, ruolo, email, attese, crediti):
    html = pagina(ruolo, email)
    assert voci(html) == attese
    assert saldi(html) == crediti


@pytest.mark.integration
@pytest.mark.parametrize("ruolo,email,attese,crediti", CASI)
def test_una_sola_connessione_per_pagina(base, ruolo, email, attese, crediti):
    pagina(ruolo, email)
    assert len(base.aperte) == 1


@pytest.mark.integration
@pytest.mark.parametrize("ruolo,connessioni", [("winery", 0), ("admin", 0), ("business", 0), ("studio", 1)])
def test_con_i_saldi_gia_letti_si_legge_solo_il_permesso(base, ruolo, connessioni):
    html = pagina(ruolo, "guarda@example.test", {"wine": 8, "generic": 6})
    assert saldi(html) == (["6"] if ruolo == "business" else ["8", "6"])
    assert len(base.aperte) == connessioni
    if ruolo == "studio":
        assert not set(CREA) & set(voci(html))


@pytest.mark.integration
def test_un_saldo_illeggibile_non_cambia_i_permessi(base):
    base.execute("DROP VIEW available_credit_ledger")
    html = pagina("studio", "guarda@example.test")
    assert saldi(html) == ["—", "—"]
    assert voci(html) == vino(*STUDIO, crea=False)


@pytest.mark.integration
def test_un_permesso_illeggibile_non_nasconde_saldi_ne_voci(base):
    base.execute("DROP TABLE studio_clients")
    html = pagina("studio", "guarda@example.test")
    assert saldi(html) == ["3", "0"]
    assert voci(html) == vino(*STUDIO)


def test_senza_database_la_pagina_si_apre(monkeypatch):
    def rotto():
        raise RuntimeError("database non raggiungibile")

    monkeypatch.setattr(app_db, "pg", rotto)
    monkeypatch.setattr(switches, "is_enabled", lambda key: key == "link")
    html = pagina("studio", "crea@example.test")
    assert saldi(html) == ["—", "—"] and voci(html) == vino(*STUDIO)


def scelta(numero, email):
    return gs1_ui._choose_winery({"id": numero, "role": "studio", "email": email}).body.decode()


@pytest.mark.integration
@pytest.mark.parametrize("numero,email,attese", [
    (4, "crea@example.test", [("11", "Alfa"), ("10", "zeta")]),
    (5, "guarda@example.test", [("11", "Alfa")]),
    (6, "collaboratore@example.test", []),
])
def test_scelta_della_cantina_propone_le_stesse_cantine(base, numero, email, attese):
    html = scelta(numero, email)
    assert re.findall(r'href="/app/wine-formats\?winery_id=(\d+)">([^<]+)</a>', html) == attese
    assert ("Chiedi alla cantina il permesso" in html) is (not attese)
    # Lo stesso elenco del controllo centrale dei permessi.
    assert sorted(int(n) for n, _ in attese) == auth_core.studio_allowed_wineries(numero, need="create")


@pytest.mark.integration
def test_scelta_della_cantina_una_connessione_piu_quella_del_menu(base):
    scelta(4, "crea@example.test")
    assert len(base.aperte) == 2


@pytest.mark.parametrize("link,atteso", [(True, "Pacchetti QR Link"), (False, "Saldo, ordini e movimenti")])
def test_voce_crediti_dell_azienda_dice_che_cosa_si_trova(monkeypatch, link, atteso):
    monkeypatch.setattr(switches, "is_enabled", lambda key: link and key == "link")
    html = pagina("business", "azienda@example.test", {"wine": 0, "generic": 1})
    voce = html.split('<a href="/app/billing" class="navItem">')[1].split("</a>")[0]
    assert re.findall(r"<small>([^<]*)</small>", voce) == [atteso]
    assert '<span class="navTitle">Crediti</span>' in voce


def rotte(elenco):
    """Tutte le rotte dell'app, comprese quelle dentro i router inclusi."""
    for rotta in elenco:
        dentro = getattr(rotta, "original_router", None)
        yield from rotte(dentro.routes) if dentro is not None else [rotta]


def test_un_solo_gestore_per_chi_lavora_sull_etichetta():
    """Le modifiche passano tutte dal modulo con controllo dell'origine e registro."""
    from qrfacile_app.main import app

    gestori = [(r.path, r.endpoint.__module__) for r in rotte(app.routes) if getattr(r, "path", "").startswith("/app/label/{label_id}/")]
    for indirizzo in ("acl/assign", "acl/clear", "management/set"):
        trovati = [modulo for percorso, modulo in gestori if percorso == f"/app/label/{{label_id}}/{indirizzo}"]
        assert trovati == ["qrfacile_app.collaboration_management_ui"], indirizzo
    assert [p for p, modulo in gestori if modulo == "qrfacile_app.label_acl_ui"] == ["/app/label/{label_id}/acl"]
