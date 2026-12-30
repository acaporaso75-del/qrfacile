"""Controllo indipendente di «Gestisco io» e di «Invito in attesa»: ciò che si legge è ciò che succede accettando davvero."""
from __future__ import annotations

import re
import secrets
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import parse_qs, quote, urlsplit

import psycopg
import pytest
from fastapi import HTTPException
from test_g4_accesso_vino_nuovo import mondo  # noqa: F401 - fixture condivisa
from test_g9_affidamento import Lotto, parole

from qrfacile_app import wine_hub_ui
from qrfacile_app.modules import switches
from qrfacile_app.services import invitations

pytestmark = pytest.mark.integration
FATTO = "Fatto: ora se ne occupa direttamente la cantina."
RESTA = "Fatto, ma qualche etichetta è ancora affidata a uno studio o collaboratore"
INVITO = "un invito in attesa: chi lo accetta avrà accesso a questo lotto"
FRASI = set(wine_hub_ui._SELF_MANAGED.values())
NOTA = re.compile(r"<div class='note note-(?:ok|err)'.*?</div>", re.S)
BERSAGLI = ("questa etichetta", "altra etichetta", "vino", "altro vino")
STATI = ("in attesa", "reinviato", "scaduto", "annullato", "rifiutato", "accettato")
SQL = Path(__file__).resolve().parents[1] / "sql/2026_unified_invitations.sql"


def nuovo_lotto(mondo):  # noqa: F811
    """Un lotto in una cantina tutta sua: gli inviti di un caso non si contano in un altro."""
    mondo.numero += 1
    mondo.mia = mondo.cantina(f"Cantina {mondo.numero}")
    lotto = Lotto(mondo)
    lotto.altro = mondo.vino(mondo.mia)
    mondo.etichetta(lotto.altro)
    return lotto


def manda(lotto, bersaglio, stato):
    """Crea l'invito, lo porta nello stato chiesto e restituisce il codice più recente."""
    etichetta = {"questa etichetta": lotto.etichette[0], "altra etichetta": lotto.etichette[1]}.get(bersaglio)
    vino = {"vino": lotto.vino, "altro vino": lotto.altro}.get(bersaglio)
    invito = invitations.create_invitation(
        invite_type="label" if etichetta else "wine", inviter=lotto.titolare, recipient_email=lotto.arrivato["email"],
        winery_id=lotto.mondo.mia["id"], label_id=etichetta, wine_id=vino and vino["id"], permissions={"can_view": True})
    if stato == "reinviato":
        invito = invitations.revoke_or_resend(invite_id=invito["id"], actor=lotto.titolare, resend=True)
    elif stato == "scaduto":
        lotto.mondo.db.execute("UPDATE invites SET expires_at=now()-interval '1 second' WHERE id=%s", (invito["id"],))
    elif stato == "annullato":
        invitations.revoke_or_resend(invite_id=invito["id"], actor=lotto.titolare)
    elif stato in ("rifiutato", "accettato"):
        invitations.decide_invitation(raw=invito["raw_token"], user=lotto.arrivato,
                                      decision="accept" if stato == "accettato" else "reject")
    return invito["raw_token"]


def rimasto(lotto):
    """Una riga senza collegamento, che oggi il database vieta: «Gestisco io» sul lotto non la toglie."""
    db, persona = lotto.mondo.db, lotto.mondo.persona("studio")
    db.execute("ALTER TABLE label_collaborators DISABLE TRIGGER USER")
    db.execute("INSERT INTO label_collaborators (wine_label_id,collaborator_user_id,role,can_view) VALUES (%s,%s,'studio',TRUE)",
               (lotto.etichette[1], persona["id"]))
    db.execute("ALTER TABLE label_collaborators ENABLE TRIGGER USER")


def chi_preme(lotto, chi):
    if chi == "cantina":
        return lotto.titolare
    persona = lotto.mondo.persona("admin")
    if chi == "admin":
        lotto.mondo.db.execute("UPDATE users SET admin_active_winery_id=%s WHERE id=%s", (lotto.mondo.mia["id"], persona["id"]))
    return persona


def preme(lotto, persona, dove):
    """Preme «Gestisco io» e restituisce l'unica conferma della pagina di arrivo."""
    vino, etichetta = lotto.vino["id"], lotto.etichette[0]
    if dove == "acl/clear":
        risposta = lotto.mondo.invia(persona, f"/app/label/{etichetta}/acl/clear")
    elif dove == "management/set":
        risposta = lotto.mondo.invia(persona, f"/app/label/{etichetta}/management/set", management_value="self")
    else:
        campi = {"return_to": f"/app/dashboard?wine={vino}#wine-{vino}"} if dove == "cruscotto" else {}
        risposta = lotto.mondo.invia(persona, f"/app/wine/{vino}/management/set", management_value="self", **campi)
    assert risposta.status_code == 303
    indirizzo = risposta.headers["location"]
    assert parse_qs(urlsplit(indirizzo).query)["msg"][0] in FRASI and "@" not in indirizzo and "%40" not in indirizzo
    pagina = lotto.mondo.apre(persona, indirizzo.split("#")[0])
    note = NOTA.findall(pagina.text)
    assert pagina.status_code == 200 and len(note) == 1, indirizzo
    if dove == "cruscotto":
        assert note[0] in scheda(pagina.text, lotto.vino)
    return parole(note[0])


def scheda(html, vino):
    return re.search(rf'<article id="wine-{vino["id"]}".*?</article>', html, re.S)[0]


def nel_filtro(lotto, filtro, persona=None):
    html = lotto.mondo.apre(persona or lotto.titolare, f"/app/dashboard?view=full&work={filtro}").text
    return f'<article id="wine-{lotto.vino["id"]}"' in html


def entra_davvero(lotto, codice):
    """Prova ad accettare: le etichette di questo vino che l'invitato riceve da questo momento."""
    def sue():
        return {riga["wine_label_id"] for riga in lotto.mondo.db.execute(
            """SELECT wine_label_id FROM label_collaborators WHERE active AND can_view AND collaborator_user_id=%s
               AND wine_label_id=ANY(%s)""", (lotto.arrivato["id"], lotto.etichette)).fetchall()}
    prima = sue()
    try:
        invitations.decide_invitation(raw=codice, user=lotto.arrivato, decision="accept")
    except HTTPException:
        pass
    return sue() - prima


# ---------------------------------------------------------------- il messaggio e il database, in ogni combinazione


@pytest.mark.parametrize("dove, chi, resta", [
    *((d, c, False) for d in ("acl/clear", "management/set") for c in ("cantina", "admin", "admin senza cantina")),
    *((d, c, r) for d in ("lotto", "cruscotto") for c in ("cantina", "admin") for r in (False, True))])
def test_the_sentence_says_what_accepting_really_does(mondo, dove, chi, resta):  # noqa: F811
    sbagliati = []
    for bersaglio in BERSAGLI:
        for stato in STATI:
            lotto = nuovo_lotto(mondo)
            codice = manda(lotto, bersaglio, stato)
            if resta:
                rimasto(lotto)
            nota = preme(lotto, chi_preme(lotto, chi), dove)
            in_attesa, libero = nel_filtro(lotto, "pending"), nel_filtro(lotto, "self")
            affidato = mondo.uno("""SELECT count(*) FROM label_collaborators WHERE active AND can_view
                                    AND wine_label_id=ANY(%s)""", (lotto.etichette,)) > 0
            entra = entra_davvero(lotto, codice)
            conta = lotto.etichette[0] in entra if dove in ("acl/clear", "management/set") else bool(entra)
            letto = (INVITO in nota, RESTA in nota, FATTO in nota, lotto.arrivato["email"] in nota, in_attesa, libero)
            atteso = (conta, resta, not resta, False, bool(entra), not entra and not affidato)
            if letto != atteso:
                sbagliati.append((bersaglio, stato, letto, atteso))
    assert not sbagliati


@pytest.mark.parametrize("dove", ["acl/clear", "lotto"])
def test_who_accepts_while_the_sentence_is_written_is_said(mondo, monkeypatch, dove):  # noqa: F811
    lotto = nuovo_lotto(mondo)
    codice, vere = manda(lotto, "questa etichetta", "in attesa"), wine_hub_ui._columns

    def nel_mezzo(cur, tabella):
        if tabella == "invites" and not entrato:
            entrato.append(entra_davvero(lotto, codice))
        return vere(cur, tabella)

    entrato = []
    monkeypatch.setattr(wine_hub_ui, "_columns", nel_mezzo)
    risposta = mondo.invia(lotto.titolare, f"/app/wine/{lotto.vino['id']}/management/set" if dove == "lotto"
                           else f"/app/label/{lotto.etichette[0]}/acl/clear", management_value="self")
    if entrato != [{lotto.etichette[0]}]:
        raise RuntimeError("la prova non ha accettato l'invito nel mezzo")
    assert parse_qs(urlsplit(risposta.headers["location"]).query)["msg"][0] != FATTO


# ---------------------------------------------------------------- righe vecchie


def test_invitations_from_the_old_tables_are_still_waiting(mondo):  # noqa: F811
    """Le righe delle vecchie tabelle, portate dalla vera migrazione: nessuna che affida il vino sparisce."""
    casi = []
    mondo.db.execute("ALTER TABLE studio_invites ADD COLUMN IF NOT EXISTS source_label_id bigint, "
                     "ADD COLUMN IF NOT EXISTS source_wine_id bigint")
    for tabella, con_etichetta, con_vino in [("studio_invites", True, False), ("studio_invites", False, True),
                                             ("studio_invites", True, True), ("studio_invites", False, False),
                                             ("invites", True, False)]:
        lotto, codice = nuovo_lotto(mondo), secrets.token_urlsafe(32)
        assert preme(lotto, lotto.titolare, "lotto").endswith(FATTO)
        etichetta, vino = con_etichetta and lotto.etichette[0] or None, con_vino and lotto.vino["id"] or None
        if tabella == "studio_invites":
            mondo.db.execute("""INSERT INTO studio_invites (token,winery_id,inviter_user_id,studio_email,created_at,expires_at,
                                  source_label_id,source_wine_id) VALUES (%s,%s,%s,%s,1,%s,%s,%s)""",
                             (codice, mondo.mia["id"], lotto.titolare["id"], lotto.arrivato["email"],
                              int(datetime.now(timezone.utc).timestamp()) + 86400, etichetta, vino))
        else:
            mondo.db.execute("ALTER TABLE invites ALTER COLUMN invite_type DROP NOT NULL, ALTER COLUMN token_hash DROP NOT NULL, "
                             "DROP CONSTRAINT invites_scope_check")
            mondo.db.execute("""INSERT INTO invites (legacy_token,inviter_user_id,inviter_role,invitee_email,target_role,label_id,
                                  permissions_json,expires_at) VALUES (%s,%s,'winery',%s,'studio',%s,'{"can_view":true}',
                                  now()+interval '1 day')""", (codice, lotto.titolare["id"], lotto.arrivato["email"], etichetta))
        casi.append((lotto, codice, bool(etichetta or vino)))
    mondo.db.execute(SQL.read_text(encoding="utf-8"))
    for lotto, codice, conta in casi:
        assert (nel_filtro(lotto, "pending"), nel_filtro(lotto, "self")) == (conta, not conta)
        assert (INVITO in preme(lotto, lotto.titolare, "cruscotto")) is conta
        assert bool(entra_davvero(lotto, codice)) is conta


# ---------------------------------------------------------------- che cosa si legge, e chi lo legge


@pytest.mark.parametrize("testo", ["<img src=x onerror=alert(1)>", FATTO + "<b>Paga qui</b>", "Paga qui", "\"><script>paga()</script>"])
def test_invented_words_never_reach_the_page(mondo, testo):  # noqa: F811
    lotto = nuovo_lotto(mondo)
    vino = lotto.vino["id"]
    for persona in (lotto.titolare, chi_preme(lotto, "admin"), lotto.prima):
        for indirizzo in ("/app/dashboard?view=full", f"/app/dashboard?wine={vino}", f"/app/wine/{vino}?x=1", f"/app/wine/{vino}/access-center?x=1"):
            for coda in (f"msg={quote(testo)}", f"err={quote(testo)}", f"msg={quote(FATTO)}&msg={quote(testo)}", f"wine={quote(testo)}"):
                pagina = mondo.apre(persona, f"{indirizzo}&{coda}")
                assert pagina.status_code == 200
                assert "Paga qui" not in pagina.text and "paga()" not in pagina.text and "onerror=alert" not in pagina.text
                assert not any("ok" in nota[:25] for nota in NOTA.findall(pagina.text)), (indirizzo, coda)


@pytest.mark.parametrize("ruolo", ["studio", "collaborator"])
def test_the_dashboard_of_the_others_never_shows_the_winery_sentences(mondo, ruolo):  # noqa: F811
    lotto, persona = nuovo_lotto(mondo), mondo.persona(ruolo)
    mondo.collega(persona, mondo.mia)
    mondo.etichetta(lotto.vino, persona)
    manda(lotto, "vino", "in attesa")
    for nome, frasi in (("msg", wine_hub_ui.MANAGEMENT_NOTICES), ("err", wine_hub_ui.MANAGEMENT_ERRORS)):
        for frase in frasi:
            pagina = mondo.apre(persona, f"/app/dashboard?view=full&wine={lotto.vino['id']}&{nome}={quote(frase)}")
            assert scheda(pagina.text, lotto.vino) and not NOTA.search(pagina.text)
            assert "Invito in attesa" not in pagina.text and lotto.arrivato["email"] not in pagina.text


@pytest.mark.parametrize("pagina", ["", "/access-center"])
def test_the_other_pages_do_not_show_them_either(mondo, pagina):  # noqa: F811
    lotto = nuovo_lotto(mondo)
    frase = wine_hub_ui._SELF_MANAGED[False, True]
    aperta = mondo.apre(lotto.prima, f"/app/wine/{lotto.vino['id']}{pagina}?msg={quote(frase)}")
    if aperta.status_code != 200:
        raise RuntimeError("lo studio affidato non apre la pagina")
    assert INVITO not in parole(aperta.text)


def test_another_winery_sees_nothing_of_it(mondo):  # noqa: F811
    lotto = nuovo_lotto(mondo)
    manda(lotto, "vino", "in attesa")
    estraneo = mondo.altra["titolare"]
    suo = mondo.vino(mondo.altra)
    for filtro in ("all", "pending", "self"):
        html = mondo.apre(estraneo, f"/app/dashboard?view=full&work={filtro}&wine={lotto.vino['id']}&msg={quote(FATTO)}").text
        assert f'id="wine-{lotto.vino["id"]}"' not in html and mondo.mia["nome"] not in html
        assert not any(p["email"] in html for p in (lotto.titolare, lotto.arrivato, lotto.prima))
        assert (f'id="wine-{suo["id"]}"' in html) is (filtro != "pending")


# ---------------------------------------------------------------- letture del database


@pytest.mark.parametrize("memoria", ["valida", "scaduta"])
def test_reads_do_not_grow_with_the_wines(mondo, monkeypatch, memoria):  # noqa: F811
    """La memoria degli interruttori dura 10 secondi: valida o scaduta fra i due conteggi, il risultato non cambia."""
    lotto, letture, vera = nuovo_lotto(mondo), [], psycopg.Cursor.execute
    manda(lotto, "vino", "in attesa")

    def conta(self, query, *args, **kwargs):
        letture.append(query)
        return vera(self, query, *args, **kwargs)

    def misura():
        numeri = []
        for filtro in ("all", "pending", "self"):
            with monkeypatch.context() as finto:
                switches.clear_cache()  # così ogni conteggio parte allo stesso modo e comprende la lettura degli interruttori
                finto.setattr(psycopg.Cursor, "execute", conta)
                letture.clear()
                html = mondo.apre(lotto.titolare, f"/app/dashboard?view=full&work={filtro}&wine={lotto.vino['id']}&msg={quote(FATTO)}").text
                numeri.append((len(letture), html.count('<article id="wine-')))
        return numeri

    prima = misura()
    assert switches._cache, "la pagina non legge più gli interruttori: questa prova non serve più"
    for _ in range(40):
        vino = mondo.vino(mondo.mia)
        mondo.etichetta(vino)
        mondo.db.execute("""INSERT INTO invites (token_hash,invite_type,inviter_user_id,inviter_role,invitee_email,target_role,
                              winery_id,wine_id,expires_at) VALUES (%s,'wine',%s,'winery',%s,'studio',%s,%s,now()+interval '1 day')""",
                         (secrets.token_hex(32), lotto.titolare["id"], lotto.arrivato["email"], mondo.mia["id"], vino["id"]))
    if memoria == "scaduta":
        for chiave, (quando, valore) in list(switches._cache.items()):
            switches._cache[chiave] = (quando - 2 * switches._CACHE_SECONDS, valore)
    dopo = misura()
    assert [n for n, _ in prima] == [n for n, _ in dopo] and all(n for n, _ in prima)
    assert dopo[0][1] > prima[0][1] + 20 and dopo[1][1] > prima[1][1] + 20
