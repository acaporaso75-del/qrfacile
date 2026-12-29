"""Verifica indipendente: molte combinazioni casuali di affidamenti e inviti, confrontate con una regola scritta a parte."""
from __future__ import annotations

import random
import re
import secrets
import time

import psycopg
import pytest
from test_g4_accesso_vino_nuovo import mondo  # noqa: F401 - fixture condivisa
from test_g9_affidamento import parole
from test_g11_affidi import amministratore

from qrfacile_app import dashboard_ui, wine_hub_ui
from qrfacile_app.modules import switches
from qrfacile_app.services import invitations

pytestmark = pytest.mark.integration
EMAIL = re.compile(r"[\w.]+@example\.invalid")
CASA, CERCA = "/app/dashboard?view=full", "/app/labels/search"
SCADENZA = {"valido": "now()+interval '1 day'", "scaduto": "now()-interval '1 minute'"}
CHIUSI = {"expired": {}, "rejected": {"rejected_at": "now()"}, "revoked": {"revoked_at": "now()"},
          "accepted": {"accepted_at": "now()"}}


def scrive_invito(mondo, cantina, tipo, chi, *, vino=None, etichetta=None, stato="valido"):  # noqa: F811
    """Riga scritta direttamente: l'app limita quanti inviti si mandano di seguito."""
    campi = {"expires_at": SCADENZA.get(stato, SCADENZA["valido"]), **CHIUSI.get(stato, {})}
    valori = [secrets.token_hex(32), tipo, cantina["titolare"]["id"], chi["email"], cantina["id"], vino, etichetta,
              "pending" if stato in SCADENZA else stato, chi["id"] if stato == "accepted" else None]
    mondo.db.execute(f"""INSERT INTO invites (token_hash,invite_type,inviter_user_id,inviter_role,invitee_email,target_role,winery_id,
                           wine_id,label_id,status,accepted_by_user_id,{','.join(campi)})
                         VALUES (%s,%s,%s,'winery',%s,'studio',%s,%s,%s,%s,%s,{','.join(campi.values())})""", valori)


def affida(mondo, etichetta, chi, attivo=True, vede=True):  # noqa: F811
    mondo.db.execute("""INSERT INTO label_collaborators (wine_label_id,collaborator_user_id,role,can_view,can_edit,active)
                        VALUES (%s,%s,'studio',%s,%s,%s)""", (etichetta, chi["id"], vede, vede, attivo))


def vecchio_invito(mondo, cantina, chi, etichetta, vino):  # noqa: F811
    mondo.db.execute("ALTER TABLE studio_invites ADD COLUMN IF NOT EXISTS source_label_id bigint, "
                     "ADD COLUMN IF NOT EXISTS source_wine_id bigint")
    mondo.db.execute("""INSERT INTO studio_invites (token,winery_id,inviter_user_id,studio_email,created_at,expires_at,source_label_id,
                          source_wine_id) VALUES (%s,%s,%s,%s,1,%s,%s,%s)""",
                     (secrets.token_hex(16), cantina["id"], cantina["titolare"]["id"], chi["email"], int(time.time()) + 86400,
                      etichetta, vino))


def riempie(mondo, cantina, persone, dado, quanti):  # noqa: F811
    """Lotti a caso. Per ogni etichetta si ricorda chi ci lavora e quali inviti validi la riguardano."""
    lotti = {}
    for numero in range(quanti):
        vino = mondo.vino(cantina, f"Vino {cantina['id']}-{numero}")
        etichette = {mondo.etichetta(vino): (set(), set()) for _ in range(dado.choice((0, 1, 1, 2, 3, 4)))}
        # Un lotto tutto di una persona, tutto libero oppure misto: i casi delicati devono capitare spesso.
        modo = dado.choice(("uguali", "liberi", "misti", "misti"))
        for etichetta, (chi_lavora, _) in etichette.items():
            for chi in persone[:1] if modo == "uguali" else dado.sample(persone, dado.choice((0, 0, 1, 1, 2))):
                stato = "attivo" if modo == "uguali" else "tolto" if modo == "liberi" else dado.choice(("attivo", "attivo", "tolto", "tolto_vecchio"))
                affida(mondo, etichetta, chi, stato == "attivo", stato != "tolto")
                if stato == "attivo":
                    chi_lavora.add(chi["email"])
        per_il_vino = False
        for _ in range(dado.choice((0, 0, 1, 2, 3))):
            tipo = dado.choice(("wine", "wine", "label", "label", "studio", "collaborator", "vecchio"))
            stato = dado.choice(("valido", "valido", "scaduto", *CHIUSI))
            etichetta, chi = dado.choice([*etichette, None]), dado.choice(persone)
            if tipo == "vecchio":
                vecchio_invito(mondo, cantina, chi, etichetta, vino["id"])
                continue
            if tipo == "label" and etichetta is None:
                continue
            scrive_invito(mondo, cantina, tipo, chi, vino=vino["id"] if tipo != "label" else None,
                          etichetta=etichetta if tipo == "label" else None, stato=stato)
            if stato == "valido" and tipo == "wine":
                per_il_vino = True
                for _, inviti in etichette.values():
                    inviti.add("per tutto il vino")
            elif stato == "valido" and tipo == "label":
                etichette[etichetta][1].add("per questa etichetta")
        lotti[vino["id"]] = (etichette, per_il_vino)
    return lotti


def atteso_dal_lotto(etichette, per_il_vino):
    """La regola, scritta senza guardare il codice: ogni etichetta e' di qualcuno, oppure aspetta, oppure e' della cantina."""
    invitati = per_il_vino or any(inviti for _, inviti in etichette.values())
    situazioni = {"affidata" if chi else "attesa" if inviti else "cantina" for chi, inviti in etichette.values()}
    if not etichette:
        situazioni = {"attesa" if invitati else "cantina"}
    persone = set().union(*(chi for chi, _ in etichette.values()))
    parola = "Gestione mista" if len(situazioni) > 1 else {
        "affidata": "Studio o collaboratore", "attesa": "Invito in attesa", "cantina": "Gestisco io"}[situazioni.pop()]
    return parola, persone, invitati


def righe_ricerca(html):
    return {int(numero): testo for testo, numero in re.findall(
        r'(?s)<div class="labelManagement labelManagement-\w+">(.*?)href="/app/label/(\d+)/acl"', html)}


def schede_cruscotto(html):
    return {int(numero): testo for numero, testo in re.findall(r'(?s)<article id="wine-(\d+)"(.*?)</article>', html)}


def differenze(mondo, chi, lotti):  # noqa: F811
    """Ogni punto in cui una delle quattro pagine non dice cio' che la regola prevede."""
    trovate = []

    def confronta(dove, visto, atteso):
        if visto != atteso:
            trovate.append((dove, visto, atteso))

    def pagina(indirizzo):
        risposta = mondo.apre(chi, indirizzo)
        assert risposta.status_code == 200, indirizzo
        return risposta.text

    def parla_di_inviti(testo):
        return "invito in attesa" in testo.lower()

    attesi = {vino: atteso_dal_lotto(*dati) for vino, dati in lotti.items()}
    etichette = {numero: dati for gruppo, _ in lotti.values() for numero, dati in gruppo.items()}
    schede, righe = schede_cruscotto(pagina(CASA)), righe_ricerca(pagina(CERCA))
    confronta("cruscotto: lotti", set(schede), set(lotti))
    confronta("ricerca: etichette", set(righe), set(etichette))
    for vino, (parola, persone, invitati) in attesi.items():
        riquadro = re.search(r'(?s)class="dashboardManagementText">(.*?)</div>', schede[vino])[1]
        confronta(f"cruscotto {vino}", (re.search(r"<b>(.*?)</b>", riquadro)[1], set(EMAIL.findall(riquadro)), parla_di_inviti(riquadro)),
                  (parola, persone, invitati))
        riga = parole(re.search(r"(?s)<b>Stato corrente:</b>(.*?)</div>", pagina(f"/app/wine/{vino}"))[1])
        gruppi = {frozenset(chi_lavora) for chi_lavora, _ in lotti[vino][0].values()}
        if persone:
            frase = "Assegnato a" if len(gruppi) == 1 else (
                "Solo alcune etichette" if len(gruppi - {frozenset()}) == 1 else "Etichette affidate a persone diverse")
        else:
            frase = {"Gestisco io": "Gestione diretta della cantina"}.get(parola, parola)
        confronta(f"lotto {vino}", (frase in riga, set(EMAIL.findall(riga)), parla_di_inviti(riga)), (True, persone, invitati))
    for numero, (chi_lavora, inviti) in etichette.items():
        riga = parole(righe[numero])
        parola = "Assegnata a:" if chi_lavora else "Invito in attesa" if inviti else "Gestisco io"
        confronta(f"ricerca {numero}", (parola in riga, set(EMAIL.findall(riga)), parla_di_inviti(riga)), (True, chi_lavora, bool(inviti)))
        testo = parole(pagina(f"/app/label/{numero}"))
        testo = testo[testo.index("Chi lavora su questa etichetta?"):testo.index("Ordine consigliato")]
        parola = "Etichetta assegnata" if chi_lavora else "Invito in attesa" if inviti else "Gestisco io"
        confronta(f"etichetta {numero}", (parola in testo, set(EMAIL.findall(testo)), parla_di_inviti(testo)),
                  (True, chi_lavora, bool(inviti)))
        if inviti and not chi_lavora:
            confronta(f"etichetta {numero}: per che cosa", {p for p in ("per tutto il vino", "per questa etichetta") if p in testo}, inviti)
    filtri = {"assigned": lambda chi_lavora, inviti: bool(chi_lavora), "pending": lambda chi_lavora, inviti: bool(inviti),
              "self": lambda chi_lavora, inviti: not chi_lavora and not inviti}
    for filtro, vale in filtri.items():
        confronta(f"ricerca, filtro {filtro}", set(righe_ricerca(pagina(f"{CERCA}?work={filtro}"))),
                  {numero for numero, dati in etichette.items() if vale(*dati)})
        confronta(f"cruscotto, filtro {filtro}", set(schede_cruscotto(pagina(f"{CASA}&work={filtro}"))),
                  {vino for vino, (_, persone, invitati) in attesi.items() if vale(persone, invitati)})
    return trovate


def due_cantine(mondo, seme, quanti=50):  # noqa: F811
    dado, mie, altrui = random.Random(seme), [], []
    for cantina, persone in ((mondo.mia, mie), (mondo.altra, altrui)):
        for ruolo in ("studio", "studio", "collaborator", "collaborator"):
            persone.append(mondo.persona(ruolo))
            mondo.collega(persone[-1], cantina)
    return dado, mie, altrui, riempie(mondo, mondo.mia, mie, dado, quanti), riempie(mondo, mondo.altra, altrui, dado, 8)


@pytest.mark.parametrize("ruolo", ["cantina", "admin"])
@pytest.mark.parametrize("seme", [1, 2, 3, 4])
def test_the_four_pages_follow_one_rule(mondo, seme, ruolo):  # noqa: F811
    _, _, _, lotti, altri = due_cantine(mondo, seme)
    # Un invito di un'altra cantina che porta il numero di un mio vino non deve contare da nessuna parte.
    vino = next(iter(lotti))
    scrive_invito(mondo, mondo.altra, "wine", mondo.persona("studio"), vino=vino)
    for cantina, suoi in ((mondo.mia, lotti), (mondo.altra, altri)):
        chi = cantina["titolare"] if ruolo == "cantina" else amministratore(mondo, cantina)
        assert differenze(mondo, chi, suoi) == []


@pytest.mark.parametrize("seme", [1, 2, 3, 4])
def test_the_comparison_notices_a_wrong_rule(mondo, monkeypatch, seme):  # noqa: F811
    """Se una pagina contasse in un altro modo, il confronto qui sopra se ne accorgerebbe."""
    lotti, chi = due_cantine(mondo, seme)[3], mondo.mia["titolare"]
    for modulo, nome, sbagliata, dove in (
            (dashboard_ui, "_waiting_label_count", lambda r, labels: int(r["pending_invite_count"]), "cruscotto"),
            (wine_hub_ui, "_waiting_invitations", lambda cur, wine: [], "lotto")):
        with monkeypatch.context() as finto:
            finto.setattr(modulo, nome, sbagliata)
            trovate = differenze(mondo, chi, lotti)
        assert trovate and all(voce[0].startswith(dove) for voce in trovate)


def test_a_winery_sees_only_its_own(mondo):  # noqa: F811
    _, mie, altrui, lotti, altri = due_cantine(mondo, 5, 8)
    for cantina, suoi, nostri, estranei in ((mondo.mia, lotti, mie, altrui), (mondo.altra, altri, altrui, mie)):
        chi, degli_altri = cantina["titolare"], altri if suoi is lotti else lotti
        indirizzi = [CASA, CERCA, *(f"{base}&work={w}" for base in (CASA, CERCA + "?q=") for w in ("self", "assigned", "pending")),
                     *(f"/app/wine/{vino}" for vino in suoi), *(f"/app/label/{n}" for gruppo, _ in suoi.values() for n in gruppo)]
        for indirizzo in indirizzi:
            testo = mondo.apre(chi, indirizzo).text
            assert not {p["email"] for p in estranei} & set(EMAIL.findall(testo)), indirizzo
        assert {p["email"] for p in nostri} & set(EMAIL.findall(mondo.apre(chi, CASA).text))
        for vino, (gruppo, _) in degli_altri.items():
            for indirizzo in (f"/app/wine/{vino}", *(f"/app/label/{n}" for n in gruppo)):
                assert mondo.apre(chi, indirizzo).status_code == 403, indirizzo


# ---------------------------------------------------------------- studio e collaboratore


def senza_codici(html):
    """La pagina intera, ordine e numeri compresi; si tolgono solo i codici di sicurezza che cambiano a ogni apertura."""
    return re.sub(r"[A-Za-z0-9_\-.:=]{40,}", "#", html)


@pytest.mark.parametrize("ruolo", ["studio", "collaborator"])
@pytest.mark.parametrize("seme", [11, 12])
def test_the_whole_page_of_who_works_there_never_moves(mondo, seme, ruolo):  # noqa: F811
    dado, io = random.Random(seme), mondo.persona(ruolo)
    mondo.collega(io, mondo.mia)
    altri = [mondo.persona(r) for r in ("studio", "collaborator", "studio")]
    mondo.db.execute("UPDATE users SET email_verified=1")
    for persona in altri:
        mondo.collega(persona, mondo.mia)
    vini = [mondo.vino(mondo.mia, f"Vino {n}") for n in range(6)]
    etichette = {vino["id"]: [mondo.etichetta(vino) for _ in range(3)] for vino in vini}
    # Nei primi quattro lavoro a una, due o tre etichette; negli ultimi due a nessuna.
    mie = {vino["id"]: etichette[vino["id"]][:quante] for vino, quante in zip(vini, (1, 2, 3, 1), strict=False)}
    for numeri in mie.values():
        for numero in numeri:
            affida(mondo, numero, io)
    code = ["", *(f"work={w}" for w in ("self", "assigned", "pending", "all")), f"q={altri[0]['email']}", "q=Vino", "f=draft", "f=active",
            f"winery_id={mondo.mia['id']}"]
    indirizzi = [*(f"{CASA}&{c}" for c in code), *(f"{CERCA}?{c}" for c in code), *(f"/app/wine/{v}" for v in etichette),
                 *(f"/app/label/{n}" for gruppo in etichette.values() for n in gruppo)]

    def legge(chi):
        return {i: (r.status_code, senza_codici(r.text)) for i in indirizzi for r in [mondo.apre(chi, i)]}

    prima, prima_cantina = legge(io), legge(mondo.mia["titolare"])
    assert legge(io) == prima, "la pagina cambia da sola: il confronto non varrebbe"
    assert {prima[f"/app/wine/{v}"][0] for v in mie} == {200}
    tutte = [n for gruppo in etichette.values() for n in gruppo]
    non_mie = sorted(set(tutte) - {n for gruppo in mie.values() for n in gruppo})
    titolare = mondo.mia["titolare"]
    # Prima i pulsanti veri della cantina sulle etichette degli altri, poi righe a caso, anche sulle mie.
    for numero in dado.sample(non_mie, 3):
        risposta = mondo.invia(titolare, f"/app/label/{numero}/acl/assign", studio_user_id=altri[0]["id"], profile="graphic")
        assert risposta.status_code == 303
    assert mondo.invia(titolare, f"/app/wine/{vini[5]['id']}/management/set", management_value=f"studio:{altri[1]['id']}").status_code == 303
    mandato = invitations.create_invitation(invite_type="wine", inviter=titolare, recipient_email=altri[2]["email"],
                                            winery_id=mondo.mia["id"], wine_id=vini[0]["id"], permissions={"can_view": True})
    assert legge(io) == prima
    assert invitations.decide_invitation(raw=mandato["raw_token"], user=altri[2], decision="accept")["status"] == "accepted"
    assert legge(io) == prima
    for numero in tutte:
        for persona in altri[:2]:
            if not mondo.db.execute("SELECT 1 FROM label_collaborators WHERE active AND wine_label_id=%s AND collaborator_user_id=%s",
                                    (numero, persona["id"])).fetchone() and dado.random() < 0.5:
                affida(mondo, numero, persona, dado.random() < 0.7)
        scrive_invito(mondo, mondo.mia, "label", altri[2], etichetta=numero, stato=dado.choice(("valido", "valido", "scaduto", "revoked")))
        vecchio_invito(mondo, mondo.mia, altri[2], numero, None)
    for vino in etichette:
        scrive_invito(mondo, mondo.mia, "wine", altri[1], vino=vino)
    assert legge(io) == prima
    # La cantina, negli stessi indirizzi, le differenze le vede: il confronto non e' cieco.
    dopo_cantina = legge(titolare)
    assert all(dopo_cantina[f"/app/wine/{v}"] != prima_cantina[f"/app/wine/{v}"] for v in etichette)


# ---------------------------------------------------------------- letture


def test_more_lots_do_not_mean_more_reads(mondo, monkeypatch):  # noqa: F811
    dado, mie, _, lotti, _ = due_cantine(mondo, 21, 3)
    vera, vino = psycopg.Cursor.execute, next(v for v, (gruppo, _) in lotti.items() if gruppo)
    indirizzi = (CASA, CERCA, f"/app/wine/{vino}", f"/app/label/{next(iter(lotti[vino][0]))}")

    def misura():
        totali = []
        for indirizzo in indirizzi:
            letture = []

            def conta(self, query, *args, _letture=letture, **kwargs):
                _letture.append(query)
                return vera(self, query, *args, **kwargs)

            with monkeypatch.context() as finto:
                switches.clear_cache()
                finto.setattr(psycopg.Cursor, "execute", conta)
                assert mondo.apre(mondo.mia["titolare"], indirizzo).status_code == 200
            totali.append(len(letture))
        return totali

    prima = misura()
    riempie(mondo, mondo.mia, mie, dado, 40)
    assert misura() == prima
