"""«Gestisco io» su una sola etichetta e dal cruscotto: che cosa si legge dopo. Parole semplici nel cruscotto."""
from __future__ import annotations

import re
from urllib.parse import parse_qs, quote, urlsplit

import pytest
from test_g10_lotto import FATTO, INVITO, RESTA
from test_g4_accesso_vino_nuovo import mondo  # noqa: F401 - fixture condivisa
from test_g9_affidamento import Lotto, parole

from qrfacile_app import dashboard_ui, wine_hub_ui
from qrfacile_app.services import invitations

INVENTATO = "Scrivi subito a questo indirizzo"
CONFERMA = re.compile(r"<div class='note note-(?:ok|err)'.*?</div>", re.S)


def invita(lotto, tipo, *, etichetta=None, vino=None):
    return invitations.create_invitation(
        invite_type=tipo, inviter=lotto.titolare, recipient_email=lotto.arrivato["email"], winery_id=lotto.mondo.mia["id"],
        label_id=etichetta, wine_id=vino["id"] if vino else None, permissions={"can_view": True})


def amministratore(mondo, cantina=None):  # noqa: F811
    chi = mondo.persona("admin")
    mondo.db.execute("UPDATE users SET admin_active_winery_id=%s WHERE id=%s", (cantina and cantina["id"], chi["id"]))
    return chi


def arriva(mondo, chi, risposta):  # noqa: F811
    """La pagina che si apre dopo il pulsante: indirizzo e risposta."""
    assert risposta.status_code == 303
    dove = risposta.headers["location"].split("#")[0]
    pagina = mondo.apre(chi, dove)
    assert pagina.status_code == 200, dove
    return dove, pagina


def etichetta_a_me(lotto, chi=None, comando="acl/clear", **campi):
    chi = chi or lotto.titolare
    if comando == "management/set":
        campi["management_value"] = "self"
    dove, pagina = arriva(lotto.mondo, chi, lotto.mondo.invia(chi, f"/app/label/{lotto.etichette[0]}/{comando}", **campi))
    return dove, parole(pagina.text)


# ---------------------------------------------------------------- una sola etichetta


@pytest.mark.integration
@pytest.mark.parametrize("comando", ["acl/clear", "management/set"])
@pytest.mark.parametrize("tipo", ["label", "wine"])
@pytest.mark.parametrize("ruolo", ["cantina", "admin"])
def test_a_waiting_invitation_is_said_for_one_label(mondo, comando, tipo, ruolo):  # noqa: F811
    lotto = Lotto(mondo)
    invito = invita(lotto, tipo, etichetta=lotto.etichette[0] if tipo == "label" else None,
                    vino=lotto.vino if tipo == "wine" else None)
    dove, testo = etichetta_a_me(lotto, amministratore(mondo, mondo.mia) if ruolo == "admin" else None, comando)
    assert FATTO in testo and INVITO in testo and "Centro inviti" in testo and RESTA not in testo
    # L'altra etichetta resta affidata, l'invito resta com'era e l'indirizzo non dice chi è stato invitato.
    assert lotto.di_chi() == [lotto.prima["id"]]
    assert mondo.uno("SELECT status FROM invites WHERE id=%s", (invito["id"],)) == "pending"
    assert "%40" not in dove and "@" not in dove


@pytest.mark.integration
@pytest.mark.parametrize("caso", ["nessuno", "annullato", "scaduto", "altra etichetta", "altro vino", "alla cantina"])
def test_without_an_invitation_for_that_label_nothing_changes(mondo, caso):  # noqa: F811
    lotto = Lotto(mondo)
    if caso == "altra etichetta":
        invita(lotto, "label", etichetta=lotto.etichette[1])
    elif caso == "altro vino":
        altro = mondo.vino(mondo.mia)
        mondo.etichetta(altro)
        invita(lotto, "wine", vino=altro)
    elif caso == "alla cantina":
        invita(lotto, "studio")
    elif caso != "nessuno":
        invito = invita(lotto, "label", etichetta=lotto.etichette[0])
        if caso == "annullato":
            invitations.revoke_or_resend(invite_id=invito["id"], actor=lotto.titolare)
        else:
            mondo.db.execute("UPDATE invites SET expires_at=now()-interval '1 minute' WHERE id=%s", (invito["id"],))
    dove, testo = etichetta_a_me(lotto)
    assert urlsplit(dove).path == f"/app/wine/{lotto.vino['id']}/access-center"
    assert FATTO in testo and INVITO not in testo and RESTA not in testo


@pytest.mark.integration
@pytest.mark.parametrize("contesto", ["nessuna", "altra"])
@pytest.mark.parametrize("invitato", [False, True])
def test_the_admin_of_another_winery_reads_it_on_the_access_page(mondo, contesto, invitato):  # noqa: F811
    """La scheda del lotto per lui è chiusa: l'avviso si legge nella pagina degli accessi."""
    lotto = Lotto(mondo)
    if invitato:
        invita(lotto, "wine", vino=lotto.vino)
    dove, testo = etichetta_a_me(lotto, amministratore(mondo, mondo.altra if contesto == "altra" else None))
    assert urlsplit(dove).path == f"/app/wine/{lotto.vino['id']}/access-center"
    assert FATTO in testo and (INVITO in testo) is invitato and lotto.di_chi() == [lotto.prima["id"]]
    inventato = parole(mondo.apre(lotto.titolare, f"{urlsplit(dove).path}?msg={quote(FATTO + ' ' + INVENTATO)}").text)
    assert INVENTATO not in inventato


@pytest.mark.integration
@pytest.mark.parametrize("ritorno", ["/app/dashboard", "/app/dashboard#wine-1", "/app/wine/{}", "/app/wine/{}/access-center"])
def test_the_page_asked_for_shows_the_warning(mondo, ritorno):  # noqa: F811
    lotto = Lotto(mondo)
    invita(lotto, "wine", vino=lotto.vino)
    _, testo = etichetta_a_me(lotto, comando="management/set", return_to=ritorno.format(lotto.vino["id"]))
    assert FATTO in testo and INVITO in testo


@pytest.mark.integration
def test_who_does_not_own_the_label_reads_nothing(mondo):  # noqa: F811
    lotto = Lotto(mondo)
    invita(lotto, "wine", vino=lotto.vino)
    for chi in (lotto.prima, lotto.arrivato, mondo.altra["titolare"]):
        for comando in ("acl/clear", "management/set"):
            risposta = mondo.invia(chi, f"/app/label/{lotto.etichette[0]}/{comando}", management_value="self")
            assert risposta.status_code == 403 and "invito in attesa" not in risposta.text
    assert lotto.di_chi() == [lotto.prima["id"]] * 2


# ---------------------------------------------------------------- quali inviti contano


@pytest.mark.integration
@pytest.mark.parametrize("dove", ["lotto", "etichetta"])
def test_only_wine_and_label_invitations_count(mondo, dove):  # noqa: F811
    """Un invito alla cantina che porta anche il numero del vino o dell'etichetta non affida questo lotto."""
    lotto = Lotto(mondo)
    invita(lotto, "studio", etichetta=lotto.etichette[0], vino=lotto.vino)
    if dove == "etichetta":
        _, testo = etichetta_a_me(lotto)
    else:
        _, pagina = arriva(mondo, lotto.titolare, mondo.invia(
            lotto.titolare, f"/app/wine/{lotto.vino['id']}/management/set", management_value="self"))
        testo = parole(pagina.text)
    assert FATTO in testo and INVITO not in testo


# ---------------------------------------------------------------- cruscotto


def dal_cruscotto(lotto, valore, chi=None):
    """Sceglie nel riquadro del vino del cruscotto e preme «Salva»: il ritorno è quello scritto nel modulo."""
    chi, indirizzo = chi or lotto.titolare, f"/app/wine/{lotto.vino['id']}/management/set"
    html = lotto.mondo.apre(chi, "/app/dashboard?view=full").text
    modulo = re.search(rf'<form method="post" action="{indirizzo}".*?</form>', html, re.S)[0]
    ritorno = re.search(r'name="return_to" value="([^"]+)"', modulo)[1]
    risposta = lotto.mondo.invia(chi, indirizzo, management_value=valore, return_to=ritorno)
    assert risposta.headers["location"].endswith(f"#wine-{lotto.vino['id']}")
    return arriva(lotto.mondo, chi, risposta)[1].text


def scheda(html, vino):
    return re.search(rf'<article id="wine-{vino["id"]}".*?</article>', html, re.S)[0]


@pytest.mark.integration
@pytest.mark.parametrize("ruolo", ["cantina", "admin"])
@pytest.mark.parametrize("invitato", [False, True])
def test_the_dashboard_says_what_happened_next_to_that_wine(mondo, ruolo, invitato):  # noqa: F811
    lotto = Lotto(mondo)
    altro = mondo.vino(mondo.mia)
    if invitato:
        invita(lotto, "wine", vino=lotto.vino)
    html = dal_cruscotto(lotto, "self", amministratore(mondo, mondo.mia) if ruolo == "admin" else None)
    testo = parole(scheda(html, lotto.vino))
    assert FATTO in testo and (INVITO in testo) is invitato
    # Una volta sola, e non accanto a un altro vino.
    assert len(CONFERMA.findall(html)) == 1 and FATTO not in parole(scheda(html, altro))
    assert lotto.di_chi() == []


@pytest.mark.integration
def test_the_dashboard_says_the_other_choices_too(mondo):  # noqa: F811
    lotto = Lotto(mondo)
    assert "Studio o collaboratore assegnato al lotto" in parole(
        scheda(dal_cruscotto(lotto, f"studio:{lotto.scelto['id']}"), lotto.vino))
    assert "Questo studio o collaboratore non è collegato alla cantina" in parole(
        scheda(dal_cruscotto(lotto, f"studio:{lotto.arrivato['id']}"), lotto.vino))
    assert lotto.di_chi() == [lotto.scelto["id"]] * 2


@pytest.mark.integration
@pytest.mark.parametrize("nome", ["msg", "err"])
@pytest.mark.parametrize("frase", [INVENTATO, FATTO + " " + INVENTATO, "<b>" + INVENTATO + "</b>", "pubblicazione_tolta"])
def test_an_invented_sentence_is_never_shown(mondo, nome, frase):  # noqa: F811
    lotto = Lotto(mondo)
    for vino in ("", f"&wine={lotto.vino['id']}", "&wine=x", "&wine=%3Cb%3E"):
        for vista in ("", "&view=full"):
            risposta = mondo.apre(lotto.titolare, f"/app/dashboard?{nome}={quote(frase)}{vino}{vista}")
            assert risposta.status_code == 200 and not CONFERMA.search(risposta.text)
            assert INVENTATO not in risposta.text and "non è più pubblicato" not in risposta.text


@pytest.mark.integration
def test_a_known_sentence_is_shown_even_if_the_wine_is_not_listed(mondo):  # noqa: F811
    lotto = Lotto(mondo)
    for vino in ("", "&wine=999999", f"&wine={mondo.vino(mondo.altra)['id']}"):
        html = mondo.apre(lotto.titolare, f"/app/dashboard?msg={quote(FATTO)}{vino}").text
        assert len(CONFERMA.findall(html)) == 1 and FATTO in parole(html)
    # Chi non può decidere chi lavora sul lotto non riceve questi messaggi.
    assert not CONFERMA.search(mondo.apre(lotto.prima, f"/app/dashboard?msg={quote(FATTO)}").text)


@pytest.mark.integration
def test_the_address_carries_only_the_known_sentence(mondo):  # noqa: F811
    lotto = Lotto(mondo)
    risposta = mondo.invia(lotto.titolare, f"/app/wine/{lotto.vino['id']}/management/set", management_value="self",
                           return_to=f"/app/dashboard?wine={lotto.vino['id']}#wine-{lotto.vino['id']}")
    assert parse_qs(urlsplit(risposta.headers["location"]).query) == {"wine": [str(lotto.vino["id"])], "msg": [FATTO]}


def in_attesa(lotto):
    """Che cosa dice il cruscotto di questo vino: stato diverso da «Gestisco io», trovato con «Invito in attesa», con «Gestisco io»."""
    pagine = [lotto.mondo.apre(lotto.titolare, f"/app/dashboard?view=full&work={filtro}").text for filtro in ("all", "pending", "self")]
    segno = f'<article id="wine-{lotto.vino["id"]}"'
    stato = re.search(r'class="dashboardManagementText">.*?</div>', scheda(pagine[0], lotto.vino), re.S)[0]
    return "Gestisco io" not in parole(stato), segno in pagine[1], segno in pagine[2]


@pytest.mark.integration
@pytest.mark.parametrize("tipo, conta", [("wine", True), ("label", True), ("studio", False), ("collaborator", False), ("winery", False)])
def test_the_dashboard_counts_the_same_invitations_as_the_sentence(mondo, tipo, conta):  # noqa: F811
    """Tutti i tipi, ognuno con anche i numeri del vino e dell'etichetta: conta solo chi, accettando, entra in questo vino."""
    lotto = Lotto(mondo)
    dal_cruscotto(lotto, "self")
    assert in_attesa(lotto) == (False, False, True)
    invito = invita(lotto, tipo, etichetta=lotto.etichette[0], vino=lotto.vino)
    # La regola di prima, senza il tipo, contava anche questo invito: è il difetto corretto.
    assert mondo.uno("""SELECT count(*) FROM invites i WHERE i.winery_id=%s AND i.status='pending' AND i.expires_at>now()
                        AND (i.wine_id=%s OR i.label_id=%s)""", (mondo.mia["id"], lotto.vino["id"], lotto.etichette[0])) == 1
    assert in_attesa(lotto) == (conta, conta, not conta)
    testo = parole(dal_cruscotto(lotto, "self"))
    assert FATTO in testo and (INVITO in testo) is conta
    if tipo == "winery":
        return  # lo accetta una cantina, non chi lavora sulle etichette
    # Accettato davvero: solo i tipi contati affidano questo vino a qualcuno.
    assert invitations.decide_invitation(raw=invito["raw_token"], user=lotto.arrivato, decision="accept")["status"] == "accepted"
    assert (lotto.arrivato["id"] in lotto.di_chi()) is conta


@pytest.mark.integration
@pytest.mark.parametrize("tipo", ["wine", "label"])
def test_an_invitation_with_only_its_own_number_is_still_waiting(mondo, tipo):  # noqa: F811
    """Come li scrivono le pagine: un solo numero, quello del loro tipo."""
    lotto = Lotto(mondo)
    dal_cruscotto(lotto, "self")
    invita(lotto, tipo, etichetta=lotto.etichette[1] if tipo == "label" else None, vino=lotto.vino if tipo == "wine" else None)
    assert in_attesa(lotto) == (True, True, False)


# ---------------------------------------------------------------- scheda dell'etichetta e ricerca


def altrove(lotto, etichetta):
    """Dove risulta un invito in attesa: scheda dell'etichetta, riga della ricerca, filtro «in attesa», filtro «Gestisco io»."""
    def cerca(filtro):
        html = lotto.mondo.apre(lotto.titolare, f"/app/labels/search?work={filtro}").text
        righe = re.findall(r'(?s)class="labelManagement labelManagement-(\w+)">.*?href="/app/label/(\d+)/acl"', html)
        return {numero: stato for stato, numero in righe}

    pagina = parole(lotto.mondo.apre(lotto.titolare, f"/app/label/{etichetta}").text)
    numero = str(etichetta)
    return "Invito in attesa" in pagina, cerca("all")[numero] == "pending", numero in cerca("pending"), numero in cerca("self")


IN_ATTESA, LIBERA = (True, True, True, False), (False, False, False, True)


@pytest.mark.integration
@pytest.mark.parametrize("tipo, conta", [("wine", True), ("label", True), ("studio", False), ("collaborator", False), ("winery", False)])
def test_label_page_and_search_count_the_same_invitations(mondo, tipo, conta):  # noqa: F811
    """Tutti i tipi, ognuno con anche i numeri del vino e dell'etichetta: vale la regola del messaggio e del cruscotto."""
    lotto = Lotto(mondo)
    dal_cruscotto(lotto, "self")
    assert altrove(lotto, lotto.etichette[0]) == LIBERA
    invita(lotto, tipo, etichetta=lotto.etichette[0], vino=lotto.vino)
    assert altrove(lotto, lotto.etichette[0]) == (IN_ATTESA if conta else LIBERA)
    # Solo l'invito al vino riguarda anche l'altra etichetta.
    assert altrove(lotto, lotto.etichette[1]) == (IN_ATTESA if tipo == "wine" else LIBERA)


@pytest.mark.integration
def test_an_invitation_for_the_wine_is_waiting_on_all_its_labels(mondo):  # noqa: F811
    lotto, altro = Lotto(mondo), mondo.vino(mondo.mia)
    libera = mondo.etichetta(altro)
    dal_cruscotto(lotto, "self")
    invito = invita(lotto, "wine", vino=lotto.vino)
    assert [altrove(lotto, e) for e in (*lotto.etichette, libera)] == [IN_ATTESA, IN_ATTESA, LIBERA]
    mondo.db.execute("UPDATE invites SET expires_at=now()-interval '1 minute' WHERE id=%s", (invito["id"],))
    assert altrove(lotto, lotto.etichette[0]) == LIBERA


# ---------------------------------------------------------------- frasi per la cantina


@pytest.mark.integration
@pytest.mark.parametrize("ruolo", ["studio", "collaborator"])
def test_who_only_works_there_never_reads_the_winery_sentences(mondo, ruolo):  # noqa: F811
    lotto, persona = Lotto(mondo), mondo.persona(ruolo)
    mondo.collega(persona, mondo.mia)
    mondo.etichetta(lotto.vino, persona)
    scheda_lotto = f"/app/wine/{lotto.vino['id']}"
    codici = {"msg": ["gestione_interna", "studio_assegnato", "etichetta_assegnata", "Studio assegnato"],
              "err": ["studio_non_collegato", "scelta_non_valida"]}
    for nome, frasi in (("msg", wine_hub_ui.MANAGEMENT_NOTICES), ("err", wine_hub_ui.MANAGEMENT_ERRORS)):
        for frase in (*frasi, *codici[nome]):
            for pagina in (scheda_lotto, scheda_lotto + "/access-center"):
                risposta = mondo.apre(persona, f"{pagina}?{nome}={quote(frase)}")
                assert risposta.status_code == 200 and not CONFERMA.search(risposta.text), (pagina, frase)
    # Le altre conferme restano, e la cantina continua a leggere le sue.
    assert "Invito accettato" in parole(mondo.apre(persona, scheda_lotto + "?msg=invito_accettato").text)
    assert FATTO in parole(mondo.apre(lotto.titolare, scheda_lotto + "?msg=gestione_interna").text)


# ---------------------------------------------------------------- parole


def test_the_suggestion_is_in_plain_italian():
    html = dashboard_ui._onboarding_html([], "winery")
    assert "Passo consigliato" in parole(html) and "Step" not in parole(html)
    assert '<a class="btn btn-primary" href="/app/new-wine-master">Nuovo vino</a>' in html


@pytest.mark.integration
def test_the_dashboard_has_no_other_english_words_of_its_own(mondo):  # noqa: F811
    lotto = Lotto(mondo)
    breve, intera = (mondo.apre(lotto.titolare, f"/app/dashboard{vista}").text for vista in ("", "?view=full"))
    assert "Vedi la pagina completa" in parole(breve) and "dashboard completa" not in breve
    assert "Elenco dei vini" in parole(intera) and "Passo consigliato" in parole(intera)
    assert not re.search(r"Dashboard vini|\bStep\b", parole(intera))


@pytest.mark.integration
def test_new_wine_and_exit_are_said_the_same_way(mondo):  # noqa: F811
    lotto = Lotto(mondo)
    intera = mondo.apre(lotto.titolare, "/app/dashboard?view=full").text
    vuota = mondo.apre(lotto.titolare, "/app/dashboard?view=full&q=inesistente").text
    for html in (intera, vuota):
        voci = re.findall(r'''<a class=["']btn[^>]*href=["']/app/new-wine-master["'][^>]*>\s*([^<]+?)\s*</a>''', html)
        assert len(voci) >= 2 and set(voci) <= {"Nuovo vino", "Crea nuovo vino"}, voci
    for html in (intera, mondo.apre(lotto.titolare, f"/app/wine/{lotto.vino['id']}").text):
        testata = html.split('topbar-actions">', 1)[1].split("</main>", 1)[0]
        assert "Esci" in parole(testata) and "Logout" not in parole(testata)
