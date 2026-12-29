"""Genera dal codice la matrice di certificazione di rotte, link, pulsanti e moduli.

Uso: python scripts/build_button_matrix.py USCITA [--radice REPO]
       [--esiti CARTELLA_O_RESULTS.json ... --giro URL_DEL_GIRO]

USCITA e' un percorso senza estensione, oppure con .md o .json: vengono scritti
USCITA.json e USCITA.md. Lo script legge soltanto: non apre il database, non usa
la rete e non dichiara mai provata una voce (l'esito nasce sempre "da provare").

Con --esiti legge i risultati delle prove nel browser e li conserva per ID in
ESITI.json, accanto alla matrice: rigenerare non li perde. Vale solo una voce che
la prova ha premuto e controllato; cio' che e' ambiguo finisce fra i "non abbinati".
Pagina, testo, destinazione e ruolo devono indicare una voce sola, e le pagine servite dalla
prova al posto dell'app non contano. Se il browser ha annotato anche dominio, query, ancora e
posizione, servono a escludere le voci simili; gli esiti vecchi, che non li hanno, si leggono come
prima. Una prova riuscita che verifica soltanto un rifiuto non rende provata l'azione.
Fa eccezione solo un rimando dichiarato, con il motivo, in tests/g8_effetti_attesi.tsv: resta segnato come tale.
Contano soltanto le prove con Chromium: gli esiti degli altri motori si saltano.

Se testo o destinazione non sono scritti nel codice (il titolo di una scheda, un modulo aperto in un'altra
stringa), la voce vale solo se e' l'unica della pagina che non si puo' escludere e il posto visto dal browser
(tag, classi, contenitori) e' esattamente il suo. Dove le etichette di un pulsante non si ricavano tutte dal
codice, la nota della voce lo dice e il controllo "etichette_non_ricavabili_dal_codice" le raccoglie. Il modulo inviato da un pulsante provato e' provato con lui,
se il browser lo ha visto intorno al pulsante e la sua voce e' una sola.

Come funziona: le rotte arrivano dall'app FastAPI importata con APP_ENV=test; i
frammenti HTML dalle stringhe Python lette con l'AST, dai template e da static/.
Le variabili nelle destinazioni sono risolte solo quando il codice lo permette
(costanti, assegnazioni locali, cicli su elenchi letterali, argomenti delle
chiamate). Il resto e' segnalato come dinamico, mai indovinato.
"""

from __future__ import annotations

import argparse
import ast
import csv
import functools
import gc
import hashlib
import importlib
import inspect
import io
import itertools
import json
import logging
import os
import re
import subprocess
import sys
import tarfile
import warnings
from collections import Counter, defaultdict, deque
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import parse_qsl, unquote, urljoin, urlsplit

ESITO = "da provare"
SCONOSCIUTO = "da determinare"
RUOLI = ("visitatore", "cantina", "studio", "collaboratore", "admin", "business")
TSV_RUOLI = {"A": "cantina", "B": "cantina", "S": "studio", "C": "collaboratore",
             "D": "admin", "U": "business", "-": "visitatore"}
# require_any_role tratta il collaboratore come studio (auth_core).
CODICE_RUOLI = {"winery": ("cantina",), "studio": ("studio", "collaboratore"),
                "collaborator": ("collaboratore",), "admin": ("admin",), "business": ("business",)}
HOST_INTERNI = {"qrfacile.it", "www.qrfacile.it"}
FUORI_ROTTE = {"/docs", "/redoc", "/openapi.json", "/docs/oauth2-redirect"}

SEGNO = re.compile("\ue000(\\d+)\ue001")
DIN = re.compile("\ue010([^\ue011]*)\ue011")
TAG_UTILE = re.compile(r"<(?:a|area|button|form|input|script)\b|\bhx-(?:get|post|put|patch|delete)\b|\bonclick\b", re.I)
SQL_SCRITTURA = re.compile(
    r"\b(INSERT\s+INTO|DELETE\s+FROM|UPDATE(?=\s+[^\s]+(?:\s+(?:AS\s+)?\w+)?\s+SET\b))\s+([^\s(]+)", re.I)
JS_PERCORSO = re.compile(r"""(fetch|open|assign|replace|location(?:\.href)?\s*=|action\s*=|sendBeacon)\s*\(?\s*["'`](/[^"'`\s]*)["'`]""")
FILE_SCRITTURA = {"write_bytes", "write_text", "unlink", "rmtree"}
CSRF_NOMI = {"csrf_input", "csrf_token_for_request", "CSRF_FIELD"}
AUTENTICAZIONE = re.compile(r"get_current_user|current_user|^_?require_|session_user|COOKIE$")
PASSANTI = {"esc", "_esc", "str", "int", "quote", "escape", "e", "h", "quote_plus"}
MASSIMO = 160  # la testata comune riceve l'area da quattro pagine, con una ventina di destinazioni ciascuna
SENZA_CHIUSURA = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "source", "track", "wbr"}
# Nomi di metodi troppo comuni per attribuirli a una classe del progetto.
METODI_COMUNI = {n for t in (dict, list, set, str, bytes, Path) for n in dir(t)} | {"execute", "commit", "close", "digest"}


def codice_di(nodo) -> str:
    """ast.unparse, una volta sola per nodo: gli alberi letti non cambiano."""
    if not hasattr(nodo, "codice_noto"):
        nodo.codice_noto = ast.unparse(nodo)
    return nodo.codice_noto


@functools.lru_cache(maxsize=None)
def regola(testo, opzioni=0):
    """re.compile con una memoria senza limite: quella di Python tiene solo 512 regole."""
    return re.compile(testo, opzioni)


def cammina(radice, segna_genitore=False):
    """I nodi di ast.walk, nello stesso ordine, in un elenco: una visita sola, senza passare dai generatori."""
    nodi = [radice]
    for nodo in nodi:  # l'elenco cresce mentre lo si legge
        prima = len(nodi)
        for campo in nodo._fields:
            valore = getattr(nodo, campo, None)
            if isinstance(valore, ast.AST):
                nodi.append(valore)
            elif isinstance(valore, list):
                nodi += [x for x in valore if isinstance(x, ast.AST)]
        if segna_genitore:
            for figlio in nodi[prima:]:
                figlio.genitore = nodo
    return nodi


def din(nome: str) -> str:
    return "\ue010" + " ".join(nome.split())[:70] + "\ue011"


def mostra(testo: str) -> str:
    return DIN.sub(lambda m: "{" + m[1] + "}", testo)


# --------------------------------------------------------------------------- codice


class Funzione:
    def __init__(self, modulo, nome, nodo, classe, padre):
        self.modulo, self.nome, self.nodo, self.classe, self.padre = modulo, nome, nodo, classe, padre
        a = nodo.args
        self.posizionali = [x.arg for x in a.posonlyargs + a.args]
        self.parametri = [*self.posizionali, *(x.arg for x in a.kwonlyargs)]
        self.predefiniti = dict(zip(reversed(self.posizionali), reversed(a.defaults)))
        self.predefiniti.update({k.arg: v for k, v in zip(a.kwonlyargs, a.kw_defaults) if v is not None})
        self.varargs = {x.arg for x in (a.vararg, a.kwarg) if x}
        self.assegnati = defaultdict(list)  # nome -> nodi, None se non analizzabile
        self.aggiunte = defaultdict(list)  # nome.append(nodo)

    @functools.cached_property
    def nodi(self):
        return cammina(self.nodo)

    @property
    def dove(self):
        return f"{self.modulo.file}:{self.nodo.lineno}"


class Modulo:
    def __init__(self, nome, file, testo):
        self.nome, self.file, self.testo, self.righe = nome, file, testo, testo.splitlines()
        self.albero = ast.parse(testo)
        self.albero.modulo = self
        self.funzioni, self.classi, self.importati = {}, {}, {}
        self.assegnati, self.aggiunte = defaultdict(list), defaultdict(list)
        self.di_nodo = {}
        self._visita(self.albero, None, None, "")

    @functools.cached_property
    def nodi(self):
        return cammina(self.albero)

    def _visita(self, nodo, funzione, classe, prefisso):
        for figlio in ast.iter_child_nodes(nodo):
            figlio.genitore = nodo
            f, c, p = funzione, classe, prefisso
            if isinstance(figlio, (ast.FunctionDef, ast.AsyncFunctionDef)):
                f = Funzione(self, prefisso + figlio.name, figlio, classe, funzione)
                self.funzioni[f.nome] = self.di_nodo[figlio] = f
                c, p = None, f.nome + ".<locals>."
            elif isinstance(figlio, ast.ClassDef):
                self.classi[prefisso + figlio.name] = figlio
                c, p = prefisso + figlio.name, prefisso + figlio.name + "."
            self._registra(figlio, funzione or self)
            self._visita(figlio, f, c, p)

    def _registra(self, nodo, ambito):
        if isinstance(nodo, ast.Assign):
            for bersaglio in nodo.targets:
                self._lega(bersaglio, nodo.value, ambito)
        elif isinstance(nodo, (ast.AnnAssign, ast.NamedExpr)) and nodo.value is not None:
            self._lega(nodo.target, nodo.value, ambito)
        elif isinstance(nodo, ast.AugAssign):
            self._lega(nodo.target, None, ambito)
        elif isinstance(nodo, ast.withitem) and nodo.optional_vars is not None:
            self._lega(nodo.optional_vars, None, ambito)
        elif isinstance(nodo, ast.Call) and isinstance(nodo.func, ast.Attribute):
            if nodo.func.attr == "append" and isinstance(nodo.func.value, ast.Name) and len(nodo.args) == 1:
                ambito.aggiunte[nodo.func.value.id].append(nodo.args[0])
        elif isinstance(nodo, ast.ImportFrom):
            base = nodo.module or ""
            if nodo.level:
                pacchetto = self.nome.split(".")
                if not self.file.endswith("__init__.py"):
                    pacchetto = pacchetto[:-1]
                pacchetto = pacchetto[: len(pacchetto) - nodo.level + 1]
                base = ".".join([*pacchetto, base] if base else pacchetto)
            for a in nodo.names:
                self.importati.setdefault(a.asname or a.name, (base, a.name))
        elif isinstance(nodo, ast.Import):
            for a in nodo.names:
                if a.asname:
                    self.importati.setdefault(a.asname, (a.name, None))

    @staticmethod
    def _lega(bersaglio, valore, ambito):
        if isinstance(bersaglio, ast.Name):
            ambito.assegnati[bersaglio.id].append(valore)
        elif isinstance(bersaglio, ast.Attribute) and isinstance(bersaglio.value, ast.Name) and bersaglio.value.id == "self":
            ambito.assegnati["self." + bersaglio.attr].append(valore)
        elif isinstance(bersaglio, (ast.Tuple, ast.List)):
            coppie = (zip(bersaglio.elts, valore.elts)
                      if isinstance(valore, (ast.Tuple, ast.List)) and len(valore.elts) == len(bersaglio.elts)
                      else ((x, None) for x in bersaglio.elts))
            for x, v in coppie:
                Modulo._lega(x, v, ambito)


class Progetto:
    """Indice del codice: risolve nomi, stringhe e chiamate senza eseguire nulla."""

    def __init__(self, sorgenti: dict[str, tuple[str, str]]):
        self._pronto, self._oggetti = False, {}
        self.moduli = {n: Modulo(n, file, testo) for n, (file, testo) in sorgenti.items()}
        self.funzioni = [f for m in self.moduli.values() for f in m.funzioni.values()]
        metodi = defaultdict(list)
        for f in self.funzioni:
            if f.classe:
                metodi[f.nome.rsplit(".", 1)[-1]].append(f)
        self.metodi_unici = {n: v[0] for n, v in metodi.items() if len(v) == 1 and n not in METODI_COMUNI}
        self.metodi, self._pronto = metodi, True
        self.chiamate, self.citazioni = defaultdict(list), defaultdict(list)
        for m in self.moduli.values():
            for nodo in m.nodi:
                if isinstance(nodo, ast.Call):
                    f = self.funzione(nodo.func)
                    if f:
                        self.chiamate[f].append(nodo)
                elif isinstance(nodo, (ast.Name, ast.Attribute)) and isinstance(nodo.ctx, ast.Load):
                    f = self.funzione(nodo)
                    if f:
                        self.citazioni[f].append(nodo)
        self._riferimenti, self._scritte, self._raggiunte, self._operazioni = {}, {}, {}, {}
        self._larghe, self._condizioni, self._scritti = {}, {}, {}
        self._nomi_dubbi, self._in_corso = None, set()
        self.segnaposti, self._sopra = {}, {}  # id del pezzo dinamico -> (stringa HTML che lo contiene, tag aperti in quel punto)
        self.letture, self.attributi = defaultdict(list), defaultdict(list)
        for m in self.moduli.values():
            for nodo in m.nodi:
                if isinstance(nodo, ast.Attribute):
                    self.attributi[nodo.attr].append(nodo)
                elif isinstance(nodo, ast.Name) and isinstance(nodo.ctx, ast.Load):
                    f = self.ambito(nodo)[1]
                    while f and nodo.id not in f.parametri and nodo.id not in f.assegnati:
                        f = f.padre
                    if f:
                        self.letture[f, nodo.id].append(nodo)

    @classmethod
    def da_cartella(cls, radice: Path, pacchetto: str):
        sorgenti = {}
        for file in sorted((radice / pacchetto).rglob("*.py")):
            rel = file.relative_to(radice)
            parti = list(rel.with_suffix("").parts)
            if parti[-1] == "__init__":
                parti.pop()
            sorgenti[".".join(parti)] = (rel.as_posix(), file.read_text(encoding="utf-8-sig"))
        return cls(sorgenti)

    # -- nomi

    def ambito(self, nodo):
        """(modulo, funzione, catena dei nodi antenati). Gli alberi non cambiano: si calcola una volta sola per nodo."""
        noto = getattr(nodo, "ambito_noto", None)
        if noto is None:
            noto = self._ambito(nodo)
            if noto[0] is not None:
                nodo.ambito_noto = noto
        return noto

    @staticmethod
    def _ambito(nodo):
        catena, funzione = [], None
        while hasattr(nodo, "genitore"):
            nodo = nodo.genitore
            catena.append(nodo)
        modulo = getattr(nodo, "modulo", None)
        for x in catena:
            if modulo and x in modulo.di_nodo:
                funzione = modulo.di_nodo[x]
                break
        return modulo, funzione, catena

    def esporta(self, modulo, nome, giri=0):
        """Funzione, classe o modulo indicati da un nome globale."""
        m = self.moduli.get(modulo)
        if m is None or giri > 5:
            return None
        if nome in m.funzioni:
            return m.funzioni[nome]
        if nome in m.classi:
            return m.funzioni.get(nome + ".__init__") or m.classi[nome]
        if nome in m.importati:
            base, attributo = m.importati[nome]
            if attributo is None:
                return self.moduli.get(base)
            if f"{base}.{attributo}" in self.moduli:
                return self.moduli[f"{base}.{attributo}"]
            return self.esporta(base, attributo, giri + 1)
        return None

    def oggetto(self, nodo):
        if not self._pronto:  # l'indice dei metodi non e' ancora completo
            return self._oggetto(nodo)
        if id(nodo) not in self._oggetti:
            self._oggetti[id(nodo)] = nodo, self._oggetto(nodo)
        return self._oggetti[id(nodo)][1]

    def _oggetto(self, nodo):
        modulo, funzione, _ = self.ambito(nodo)
        if modulo is None:
            return None
        if isinstance(nodo, ast.Name):
            f = funzione
            while f:
                locale = modulo.funzioni.get(f"{f.nome}.<locals>.{nodo.id}")
                if locale:
                    return locale
                if nodo.id in f.assegnati or nodo.id in f.parametri:
                    return None
                f = f.padre
            return self.esporta(modulo.nome, nodo.id)
        if isinstance(nodo, ast.Attribute):
            if isinstance(nodo.value, ast.Name) and nodo.value.id in ("self", "cls"):
                classe = self.classe_di(funzione)
                return modulo.funzioni.get(f"{classe}.{nodo.attr}") if classe else None
            base = self.oggetto(nodo.value) if isinstance(nodo.value, (ast.Name, ast.Attribute)) else None
            if isinstance(base, Modulo):
                return self.esporta(base.nome, nodo.attr)
            chiamato = isinstance(nodo.genitore, ast.Call) and nodo.genitore.func is nodo
            return self.metodi_unici.get(nodo.attr) if chiamato else None
        return None

    def _creatore(self, nodo, livello=0):
        """Il costruttore della classe creata da "Classe(...)", anche tramite una funzione con un solo return: crea()."""
        f = self.funzione(nodo.func) if isinstance(nodo, ast.Call) and livello < 3 else None
        if f is None or f.classe:
            return f if f and f.nome.endswith(".__init__") else None
        ritorni = [x.value for x in f.nodi if isinstance(x, ast.Return)]
        return self._creatore(ritorni[0], livello + 1) if len(ritorni) == 1 else None

    def destinazioni_dell_elenco(self, nodo):
        """Gli indirizzi possibili di "indirizzi[chiave]" o di "errore.indirizzo", se sono scritti tutti nel codice; [] nel dubbio."""
        if isinstance(nodo, ast.Attribute) and isinstance(nodo.value, ast.Name):
            testi = sorted({t for v in self._valori_dell_errore(nodo) or [] for t, _ in self.risolvi(v)})
            return testi if all(t.startswith("/") for t in testi) else []
        voci = self._voci_del_dizionario(nodo.value) if isinstance(nodo, ast.Subscript) else None
        if not voci:
            return []
        testi = sorted({t for v in voci.values() for t, _ in self.risolvi(v)})
        return testi if all(t.startswith("/") for t in testi) else []

    @staticmethod
    def _tipi_raccolti(gestore):
        """I nomi in "except (Manca, Sbagliato) as errore"; "" per cio' che non e' un nome."""
        return {getattr(t, "id", "") for t in (gestore.type.elts if isinstance(gestore.type, ast.Tuple) else [gestore.type])}

    def _errori_ricevuti(self, funzione, nome=None):
        """Le classi degli errori che chi la chiama le passa: "except Manca as errore: return pagina(errore)". Con il nome di un parametro
        solo quelle, e None se una chiamata gli passa altro."""
        esito = set()
        for c in self.chiamate.get(funzione, []) if nome is None else self._solo_chiamata(funzione) or [None]:
            if c is None:
                return None
            passati = [*c.args, *(k.value for k in c.keywords)] if nome is None else [self.argomento(c, funzione, nome)]
            presi = [self._tipi_raccolti(x) for y in passati if isinstance(y, ast.Name) for x in self.ambito(c)[2]
                     if isinstance(x, ast.ExceptHandler) and x.name == y.id and x.type is not None]
            if nome is not None and (len(presi) != 1 or self.ambito(c)[1].assegnati.get(passati[0].id)):
                return None
            esito = esito.union(*presi)
        return esito

    def _dove_nascono(self, nomi):
        """Le classi del progetto con questi nomi e i punti che le creano: li' sono scritti i testi dell'errore."""
        classi = [x for m in self.moduli.values() for x in m.nodi if isinstance(x, ast.ClassDef) and x.name in nomi]
        nomi = {x.name for x in classi}
        return classi + [x for m in self.moduli.values() for x in m.nodi if nomi and isinstance(x, ast.Call) and isinstance(x.func, ast.Name) and x.func.id in nomi]

    def _valori_dell_errore(self, nodo):
        """I nodi di tutti i valori che puo' avere "errore.campo", con l'errore ricevuto come parametro; None nel dubbio."""
        funzione, campo = self.ambito(nodo)[1], nodo.attr
        if funzione is None or nodo.value.id not in funzione.parametri or nodo.value.id in funzione.assegnati:
            return None
        nomi = self._errori_ricevuti(funzione, nodo.value.id)
        tutti = [(m, x) for m in self.moduli.values() for x in m.nodi]
        classi = [(m, x) for m, x in tutti if isinstance(x, ast.ClassDef) and x.name in (nomi or ())]
        if not nomi or sorted(x.name for _, x in classi) != sorted(nomi):  # anche due classi con lo stesso nome
            return None
        if any(isinstance(x, ast.ClassDef) and any(getattr(b, "id", getattr(b, "attr", "")) in nomi for b in x.bases) for _, x in tutti):
            return None  # una classe derivata potrebbe scrivere altro
        esito, scritture = [], 0
        for m, classe in classi:
            costruttore = m.funzioni.get(f"{classe.name}.__init__")
            valori = []
            for x in costruttore.nodi if costruttore else ():
                if not isinstance(x, ast.Assign) or len(x.targets) != 1:
                    continue
                a, b = x.targets[0], x.value
                coppie = zip(a.elts, b.elts) if isinstance(a, ast.Tuple) and isinstance(b, ast.Tuple) and len(a.elts) == len(b.elts) else [(a, b)]
                valori += [v for t, v in coppie if isinstance(t, ast.Attribute) and t.attr == campo and isinstance(t.value, ast.Name) and t.value.id == costruttore.posizionali[0]]
            if len(valori) != 1:
                return None
            scritture += 1
            usi = [x for _, x in tutti if isinstance(x, ast.Name) and x.id == classe.name and isinstance(x.ctx, ast.Load)]
            crea = [x.genitore for x in usi if isinstance(x.genitore, ast.Call) and x.genitore.func is x]
            raccolta = [x for x in usi if isinstance(x.genitore, ast.ExceptHandler) or isinstance(x.genitore, ast.Tuple) and isinstance(x.genitore.genitore, ast.ExceptHandler)]
            if len(crea) + len(raccolta) != len(usi) or any(isinstance(x, ast.Attribute) and x.attr == classe.name for _, x in tutti):
                return None
            (valore,) = valori
            if isinstance(valore, ast.Name) and valore.id in costruttore.parametri and valore.id not in costruttore.assegnati:
                esito += [self.argomento(c, costruttore, valore.id) for c in crea]
            else:
                esito.append(valore)
        # Lo stesso campo scritto altrove, per esempio "errore.indirizzo = ...", potrebbe riguardare questi errori.
        altrove = sum(isinstance(x, ast.Attribute) and x.attr == campo and isinstance(x.ctx, ast.Store) for _, x in tutti)
        return esito if altrove == scritture and None not in esito else None

    def _voci_del_dizionario(self, fonte, livello=0):
        """{chiave: valore} di un dizionario: scritto li', in una variabile, in una funzione che restituisce solo quello, o
        composto con {**altro, "chiave": valore}, dove l'ultima scritta vince come in Python. None se una parte non si legge."""
        if livello > 4:
            return None
        if isinstance(fonte, ast.Name):
            f = self.ambito(fonte)[1]
            valori = f.assegnati.get(fonte.id, []) if f and fonte.id not in f.parametri else []
            if len(valori) != 1 or valori[0] is None or self._cambiato_dopo(f, fonte.id):
                return None
            return self._voci_del_dizionario(valori[0], livello + 1)
        if isinstance(fonte, ast.Call):
            f = self.funzione(fonte.func)
            ritorni = [x.value for x in f.nodi if isinstance(x, ast.Return)] if f else []
            return self._voci_del_dizionario(ritorni[0], livello + 1) if len(ritorni) == 1 else None
        if not isinstance(fonte, ast.Dict):
            return None
        voci = {}
        for chiave, valore in zip(fonte.keys, fonte.values):
            if chiave is None:
                altre = self._voci_del_dizionario(valore, livello + 1)
                if altre is None:
                    return None
                voci.update(altre)
            elif isinstance(chiave, ast.Constant):
                voci[chiave.value] = valore
            else:
                return None
        return voci

    @staticmethod
    def _cambiato_dopo(funzione, nome):
        """Il dizionario con questo nome riceve altre voci dopo essere stato scritto, o puo' riceverle: nome[x] = ..., nome |= ..., nome.update(...)."""
        def suo(nodo):
            return isinstance(nodo, ast.Name) and nodo.id == nome

        return any(isinstance(x, ast.Subscript) and suo(x.value) and not isinstance(x.ctx, ast.Load)
                   or isinstance(x, ast.AugAssign) and suo(x.target)
                   or isinstance(x, ast.Call) and isinstance(x.func, ast.Attribute) and suo(x.func.value) and x.func.attr not in ("get", "keys", "values", "items", "copy")
                   for x in funzione.nodi)

    def con_gli_oggetti(self, funzione):
        """Le funzioni raggiunte, piu' i metodi degli oggetti scritti una volta sola nel modulo: EDITOR = Editor(...), poi EDITOR.owner(...)."""
        trovate, coda = {funzione}, [funzione]
        while coda:
            f = coda.pop()
            nuove = set(self.riferimenti(f))
            for x in f.nodi:
                if isinstance(x, ast.Attribute) and isinstance(x.value, ast.Name) and self.funzione(x) is None:
                    m, casa = self.ambito(x)[0], x.value.id
                    if x.value.id in f.parametri or x.value.id in f.assegnati:
                        continue
                    if casa in m.importati:
                        base, casa = m.importati[casa]
                        m = self.moduli.get(base)
                    valori = m.assegnati.get(casa, []) if m and casa else []
                    creatore = self._creatore(valori[0]) if len(valori) == 1 else None
                    metodo = creatore.modulo.funzioni.get(f"{creatore.classe}.{x.attr}") if creatore else None
                    nuove |= {metodo} if metodo else set()
            coda += nuove - trovate
            trovate |= nuove
        return trovate

    def _di_un_elenco(self, scelta, metodo):
        """Il metodo di TIPI["pdf"].metodo, se TIPI e' un dizionario di oggetti scritto una volta sola e la chiave e' scritta li'."""
        modulo, funzione, _ = self.ambito(scelta)
        nome, chiave = scelta.value, scelta.slice
        if not isinstance(nome, ast.Name) or not isinstance(chiave, ast.Constant) or funzione and (nome.id in funzione.assegnati or nome.id in funzione.parametri):
            return None
        casa, elenco = modulo, nome.id
        for _ in range(5):
            if elenco in casa.assegnati or elenco not in casa.importati:
                break
            base, elenco = casa.importati[elenco]
            casa = self.moduli.get(base)
            if casa is None or elenco is None:
                return None
        valori = casa.assegnati.get(elenco, [])
        if len(valori) != 1 or not isinstance(valori[0], ast.Dict):
            return None
        scelti = [v for k, v in zip(valori[0].keys, valori[0].values) if isinstance(k, ast.Constant) and k.value == chiave.value]
        if len(scelti) != 1 or None in valori[0].keys or not isinstance(scelti[0], ast.Call) or not isinstance(scelti[0].func, ast.Name):
            return None
        classe = scelti[0].func.id
        for _ in range(5):  # il modulo in cui la classe e' scritta
            if classe in casa.classi or classe not in casa.importati:
                break
            base, classe = casa.importati[classe]
            casa = self.moduli.get(base)
            if casa is None or classe is None:
                return None
        return casa.funzioni.get(f"{classe}.{metodo}")

    def funzione(self, nodo):
        trovato = self.oggetto(nodo)
        return trovato if isinstance(trovato, Funzione) else None

    @staticmethod
    def classe_di(funzione):
        while funzione and not funzione.classe:
            funzione = funzione.padre
        return funzione.classe if funzione else None

    def argomento(self, chiamata, funzione, nome):
        """Nodo passato per un parametro, oppure None se non si puo' sapere."""
        for k in chiamata.keywords:
            if k.arg == nome:
                return k.value
        if any(isinstance(a, ast.Starred) for a in chiamata.args) or any(k.arg is None for k in chiamata.keywords):
            return None
        if nome in funzione.posizionali:
            indice = funzione.posizionali.index(nome)
            if funzione.classe and funzione.posizionali[0] in ("self", "cls"):
                indice -= 1
            if 0 <= indice < len(chiamata.args):
                return chiamata.args[indice]
        return funzione.predefiniti.get(nome)

    # -- grafo delle chiamate

    def riferimenti(self, funzione):
        """Funzioni nominate nel corpo, comprese quelle ricevute come argomento."""
        if funzione in self._riferimenti:
            return self._riferimenti[funzione]
        esito = self._riferimenti[funzione] = []
        visti = set()
        for nodo in itertools.chain.from_iterable(cammina(x) for x in funzione.nodo.body):
            candidati = []
            if isinstance(nodo, (ast.Name, ast.Attribute)) and isinstance(nodo.ctx, ast.Load):
                candidati = [self.funzione(nodo)]
                chiamato = isinstance(nodo.genitore, ast.Call) and nodo.genitore.func is nodo
                if isinstance(nodo, ast.Name) and candidati == [None] and chiamato:
                    f = funzione
                    while f and nodo.id not in f.parametri:
                        f = f.padre
                    if f and nodo.id not in f.assegnati:
                        for c in self.chiamate.get(f, []):
                            a = self.argomento(c, f, nodo.id)
                            if isinstance(a, (ast.Name, ast.Attribute)):
                                candidati.append(self.funzione(a))
            for c in candidati:
                if c and c is not funzione and c not in visti:
                    visti.add(c)
                    esito.append(c)
        return esito

    def raggiunte(self, funzione, massimo=99):
        """{funzione: percorso dal punto di partenza}, in ampiezza. Il codice letto non cambia: si calcola una volta sola."""
        if (funzione, massimo) not in self._raggiunte:
            self._raggiunte[funzione, massimo] = self._in_ampiezza(funzione, massimo)
        return self._raggiunte[funzione, massimo]

    def _in_ampiezza(self, funzione, massimo):
        percorsi, coda = {funzione: [funzione]}, deque([funzione])
        while coda:
            f = coda.popleft()
            if len(percorsi[f]) > massimo:
                continue
            for g in self.riferimenti(f):
                if g not in percorsi:
                    percorsi[g] = [*percorsi[f], g]
                    coda.append(g)
        return percorsi

    # -- posto nella pagina

    IGNOTO = ((),)  # un solo posto possibile, senza alcun vincolo

    def sopra_di(self, nodo, visti=frozenset()):
        """I tag che possono contenere il valore di questa espressione: una catena, dal piu' esterno, per ogni posto possibile.

        Segue il valore fino alla stringa HTML in cui viene messo, anche attraverso variabili, elenchi, funzioni e
        parametri. Un passaggio che non si sa leggere da' la catena vuota, che non esclude nulla.
        """
        if id(nodo) in self._sopra:
            return self._sopra[id(nodo)]
        if id(nodo) in visti or len(visti) > 60:
            return () if id(nodo) in visti else self.IGNOTO
        visti = visti | {id(nodo)}
        if id(nodo) in self.segnaposti:
            stringa, catena = self.segnaposti[id(nodo)]
            esito = [(*fuori, *catena) for fuori in self.sopra_di(stringa, visti)] or [tuple(catena)]
        else:
            esito = self._sopra_di(nodo, getattr(nodo, "genitore", None), visti)
        unici = tuple({tuple(map(id, c)): c for c in esito}.values())
        unici = unici if len(unici) <= 12 else self.IGNOTO
        if len(visti) == 1:
            self._sopra[id(nodo)] = unici
        return unici

    def _sopra_di(self, nodo, padre, visti):
        def tutti(nodi):
            return [c for n in nodi for c in self.sopra_di(n, visti)]

        def letture(nome, valore=None):
            f = self.ambito(nodo)[1]
            while f and nome not in f.parametri and nome not in f.assegnati:
                f = f.padre
            return tutti([x for x in self.letture[f, nome] if self._arriva(valore, x, f)]) if f else self.IGNOTO

        if isinstance(padre, (ast.FormattedValue, ast.JoinedStr, ast.List, ast.Await)):
            return tutti([padre])
        if isinstance(padre, (ast.BinOp, ast.BoolOp)):
            return tutti([padre]) if isinstance(padre, ast.BoolOp) or isinstance(padre.op, ast.Add) else self.IGNOTO
        if isinstance(padre, (ast.UnaryOp, ast.Compare, ast.If, ast.While, ast.Assert)):
            return ()  # solo una prova: qui il valore non viene mostrato
        if isinstance(padre, ast.IfExp):
            return () if nodo is padre.test else tutti([padre])
        if isinstance(padre, (ast.GeneratorExp, ast.ListComp)):
            return tutti([padre]) if nodo is padre.elt else self.IGNOTO
        if isinstance(padre, ast.Return):
            return self._sopra_funzione(self.ambito(nodo)[1], visti)
        if isinstance(padre, ast.Assign) and all(isinstance(x, ast.Name) for x in padre.targets):
            return [c for x in padre.targets for c in letture(x.id, padre.value)]
        if isinstance(padre, (ast.AugAssign, ast.AnnAssign)) and isinstance(padre.target, ast.Name):
            return letture(padre.target.id, padre.value)
        if isinstance(padre, ast.Attribute):
            chiamata = padre.genitore
            if padre.attr in ("append", "extend", "insert", "startswith", "endswith", "count"):
                return ()
            return tutti([chiamata]) if padre.attr in ("strip", "lstrip", "rstrip") and isinstance(chiamata, ast.Call) else self.IGNOTO
        nome, chiamata = (padre.arg, padre.genitore) if isinstance(padre, ast.keyword) else (None, padre)
        if not isinstance(chiamata, ast.Call) or nodo is chiamata.func:
            return self.IGNOTO
        attributo = getattr(chiamata.func, "attr", "")
        if attributo == "join" and nome is None:
            return tutti([chiamata])
        if attributo == "append" and isinstance(chiamata.func.value, ast.Name):
            return letture(chiamata.func.value.id)
        if getattr(chiamata.func, "id", "") in ("len", "bool"):
            return ()
        f = self.funzione(chiamata.func)
        if f and nome is None and nodo in chiamata.args and not any(isinstance(a, ast.Starred) for a in chiamata.args):
            i = chiamata.args.index(nodo) + bool(f.classe and f.posizionali[:1] in (["self"], ["cls"]))
            nome = f.posizionali[i] if i < len(f.posizionali) else None
        return tutti(self.letture[f, nome]) if f and nome in f.parametri else self.IGNOTO

    def _sopra_funzione(self, f, visti):
        """Dove finisce cio' che la funzione restituisce: ovunque sia chiamata."""
        if f is None or f.nodo.decorator_list:
            return self.IGNOTO
        # Un metodo puo' essere chiamato su un oggetto che non si riconosce: contano tutti i metodi con quel nome.
        usi = self.attributi[f.nome.rsplit(".", 1)[-1]] if f.classe else self.citazioni[f]
        esito = []
        for uso in usi:
            chiamata = uso.genitore
            esito += self.sopra_di(chiamata, visti) if isinstance(chiamata, ast.Call) and chiamata.func is uso else self.IGNOTO
        return esito or self.IGNOTO

    def posti_di(self, stringa, posto):
        """Il posto di un elemento con tutti i contenitori che si ricavano dal codice, uno per ogni pagina o punto in cui compare."""
        if posto is None:
            return []
        # <p> si chiude da solo davanti a un blocco: non e' detto che il browser lo lasci intorno.
        return [{**posto, "sopra": [*(n for n in fuori if n["tag"] != "p"), *posto["sopra"]]} for fuori in self.sopra_di(stringa) or self.IGNOTO]

    # -- parametri vuoti e metodi chiamati per interfaccia

    def puo_essere_vuoto(self, nodo, livello=0):
        """Falso solo se l'espressione ha di sicuro un testo."""
        if nodo is None or livello > 6:
            return True
        if isinstance(nodo, ast.Constant):
            return not nodo.value
        if self.ruolo_certo(nodo):
            return False
        if isinstance(nodo, ast.JoinedStr):
            return not any(isinstance(v, ast.Constant) and v.value for v in nodo.values)
        if isinstance(nodo, ast.BinOp) and isinstance(nodo.op, ast.Add):
            return self.puo_essere_vuoto(nodo.left, livello + 1) and self.puo_essere_vuoto(nodo.right, livello + 1)
        if isinstance(nodo, ast.IfExp):
            return self.puo_essere_vuoto(nodo.body, livello + 1) or self.puo_essere_vuoto(nodo.orelse, livello + 1)
        if isinstance(nodo, ast.Call):
            f = self.funzione(nodo.func)
            if f is None:
                return True
            if f.nome == "top_actions":
                return not any(isinstance(a, ast.Tuple) for a in nodo.args)
            ritorni = [x.value for x in f.nodi if isinstance(x, ast.Return) and self.ambito(x)[1] is f]
            return not ritorni or any(self.puo_essere_vuoto(r, livello + 1) for r in ritorni)
        if isinstance(nodo, ast.Name):
            f = self.ambito(nodo)[1]
            valori = f.assegnati.get(nodo.id) if f and nodo.id not in f.parametri else None
            return not valori or any(self.puo_essere_vuoto(v, livello + 1) for v in valori)
        return True

    def ruolo_certo(self, nodo, livello=0):
        """Vero se l'espressione e' il ruolo di chi ha superato require_any_role, che rifiuta chi non ne ha uno."""
        if livello > 6:
            return False
        if isinstance(nodo, ast.BoolOp) and isinstance(nodo.op, ast.Or):
            return self.ruolo_certo(nodo.values[0], livello + 1)
        if isinstance(nodo, ast.Name):
            f = self.ambito(nodo)[1]
            valori = f.assegnati.get(nodo.id) if f and nodo.id not in f.parametri else None
            return bool(valori) and all(v is not None and self.ruolo_certo(v, livello + 1) for v in valori)
        if isinstance(nodo, ast.Call) and isinstance(nodo.func, ast.Attribute) and nodo.func.attr in ("lower", "strip") and not nodo.args:
            return self.ruolo_certo(nodo.func.value, livello + 1)
        if isinstance(nodo, ast.Call) and isinstance(nodo.func, ast.Attribute) and nodo.func.attr == "get" and nodo.args:
            chi, campo = nodo.func.value, nodo.args[0]
        elif isinstance(nodo, ast.Subscript):
            chi, campo = nodo.value, nodo.slice
        else:
            return False
        return isinstance(campo, ast.Constant) and campo.value == "role" and self._entrato(chi)

    def _entrato(self, nodo, livello=0):
        """Vero se il valore e' sempre l'utente restituito da require_any_role."""
        if isinstance(nodo, ast.Call):
            if (getattr(nodo.func, "id", "") or getattr(nodo.func, "attr", "")) == "require_any_role":
                return True
            f = self.funzione(nodo.func)
            ritorni = [x.value for x in f.nodi if isinstance(x, ast.Return) and self.ambito(x)[1] is f] if f and livello < 4 else []
            return bool(ritorni) and all(r is not None and self._entrato(r, livello + 1) for r in ritorni)
        if isinstance(nodo, ast.Name):
            f = self.ambito(nodo)[1]
            valori = f.assegnati.get(nodo.id) if f and nodo.id not in f.parametri else None
            return bool(valori) and livello < 6 and all(v is not None and self._entrato(v, livello + 1) for v in valori)
        return False

    # -- ruoli che le condizioni del codice lasciano passare

    def _solo_chiamata(self, f):
        """Le chiamate a una funzione, se sono di sicuro tutte; None per rotte, metodi, o nomi usati in altro modo."""
        if f is None or f.classe or f.padre or f.nodo.decorator_list or not isinstance(f.nodo, ast.FunctionDef):
            return None
        if self._nomi_dubbi is None:  # nomi usati in un punto che non si sa a quale funzione porti
            self._nomi_dubbi = set()
            for m in self.moduli.values():
                for x in m.nodi:
                    if isinstance(x, (ast.Name, ast.Attribute)) and isinstance(x.ctx, ast.Load) and self.funzione(x) is None:
                        self._nomi_dubbi.add(x.id if isinstance(x, ast.Name) else x.attr)
                    elif isinstance(x, ast.Constant) and isinstance(x.value, str) and x.value.isidentifier():
                        self._nomi_dubbi.add(x.value)  # getattr(modulo, "nome")
                    elif isinstance(x, ast.alias) and x.asname and x.asname != x.name:
                        self._nomi_dubbi.add(x.name.rsplit(".", 1)[-1])
        usi = self.citazioni.get(f, [])
        if not usi or f.nome in self._nomi_dubbi:
            return None
        chiamate = [x.genitore for x in usi]
        return chiamate if all(isinstance(c, ast.Call) and c.func is x for c, x in zip(chiamate, usi)) else None

    def _da_chi_chiama(self, nodo, legami, visti, controllo):
        """Per un parametro: vero se il controllo vale per cio' che ogni chiamata gli passa. None se non e' un parametro."""
        f = self.ambito(nodo)[1]
        if f is None or nodo.id not in f.parametri:
            return None
        if nodo.id in f.assegnati or (f, nodo.id) in visti:
            return False
        if (f, nodo.id) in legami:
            valore, suoi = legami[f, nodo.id]
            return valore is not None and controllo(valore, suoi, visti | {(f, nodo.id)})
        chiamate = self._solo_chiamata(f)
        return bool(chiamate) and all((v := self.argomento(c, f, nodo.id)) is not None and controllo(v, {}, visti | {(f, nodo.id)}) for c in chiamate)

    def _di_un_ciclo(self, nodo):
        """Vero se il nome e' la variabile di una lista scritta intorno a lui: "for role in ...", non quella della funzione."""
        return any(self._posizione(g.target, nodo.id) is not None for x in self.ambito(nodo)[2]
                   if isinstance(x, (ast.ListComp, ast.GeneratorExp, ast.SetComp, ast.DictComp)) for g in x.generators)

    def e_l_utente(self, nodo, legami, visti=frozenset()):
        """Vero se il valore e' di sicuro chi ha superato require_any_role."""
        if isinstance(nodo, ast.Name) and self._di_un_ciclo(nodo):
            return False
        dal_parametro = self._da_chi_chiama(nodo, legami, visti, self.e_l_utente) if isinstance(nodo, ast.Name) else None
        if dal_parametro is not None or not isinstance(nodo, ast.Name):
            return self._entrato(nodo) if dal_parametro is None else dal_parametro
        f = self.ambito(nodo)[1]
        while f and nodo.id not in f.assegnati and nodo.id not in f.parametri:
            f = f.padre  # la funzione scritta dentro la rotta usa il suo utente
        valori = f.assegnati.get(nodo.id) if f and nodo.id not in f.parametri else None
        return bool(valori) and all(v is not None and (self._entrato(v) or self._mai_fin_qui(v, nodo)) for v in valori)

    def _mai_fin_qui(self, valore, nodo):
        """Vero se il valore e' scritto in un blocco che finisce con return o raise e che non contiene questo punto: qui non arriva.

        Un errore a meta' del blocco potrebbe essere raccolto piu' in alto: dentro try, with, o con break e continue resta il dubbio.
        """
        intorno, precedente, esce = {id(nodo), *map(id, self.ambito(nodo)[2])}, valore, False
        for x in self.ambito(valore)[2]:
            if isinstance(x, (ast.With, ast.AsyncWith)) or isinstance(x, ast.Try) and (x.finalbody or any(precedente is y for y in x.body)):
                return False
            for nome in ("body", "orelse"):
                blocco = getattr(x, nome, None)
                if isinstance(blocco, list) and any(precedente is y for y in blocco) and isinstance(blocco[-1], (ast.Return, ast.Raise)) and not isinstance(x, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    esce = esce or not any(id(y) in intorno for y in blocco) and not any(isinstance(z, (ast.Break, ast.Continue)) for y in blocco for z in ast.walk(y))
            if isinstance(x, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)):
                break
            precedente = x
        return esce

    def e_il_ruolo(self, nodo, legami, visti=frozenset()):
        """Vero se il valore e' di sicuro il ruolo di chi guarda la pagina, come lo da' require_any_role: il collaboratore vale "studio"."""
        if len(visti) > 8 or isinstance(nodo, ast.Name) and self._di_un_ciclo(nodo):
            return False
        if isinstance(nodo, ast.BoolOp) and isinstance(nodo.op, ast.Or):
            return self.e_il_ruolo(nodo.values[0], legami, visti)
        if isinstance(nodo, ast.Name):
            dal_parametro = self._da_chi_chiama(nodo, legami, visti, self.e_il_ruolo)
            if dal_parametro is not None:
                return dal_parametro
            f = self.ambito(nodo)[1]
            while f and nodo.id not in f.assegnati and nodo.id not in f.parametri:
                f = f.padre  # una funzione scritta dentro un'altra usa le sue variabili
            valori = f.assegnati.get(nodo.id) if f and nodo.id not in f.parametri else None
            return bool(valori) and all(v is not None and self.e_il_ruolo(v, legami, visti | {(f, nodo.id)}) for v in valori)
        if isinstance(nodo, ast.Call) and isinstance(nodo.func, ast.Name) and nodo.func.id == "str" and len(nodo.args) == 1:
            return self.e_il_ruolo(nodo.args[0], legami, visti)
        if isinstance(nodo, ast.Call) and isinstance(nodo.func, ast.Attribute) and nodo.func.attr in ("lower", "strip") and not nodo.args:
            return self.e_il_ruolo(nodo.func.value, legami, visti)
        if isinstance(nodo, ast.Call) and isinstance(nodo.func, ast.Attribute) and nodo.func.attr == "get" and nodo.args:
            chi, campo = nodo.func.value, nodo.args[0]
        elif isinstance(nodo, ast.Subscript):
            chi, campo = nodo.value, nodo.slice
        else:
            return False
        return isinstance(campo, ast.Constant) and campo.value == "role" and self.e_l_utente(chi, legami, visti)

    def _entrato_o_nullo(self, nodo, livello=0):
        """Vero se il valore, quando c'e', e' chi e' entrato: None if ... else signed_in_user(request)."""
        if isinstance(nodo, ast.IfExp):
            return self._entrato_o_nullo(nodo.body, livello) and self._entrato_o_nullo(nodo.orelse, livello)
        if isinstance(nodo, ast.Name) and livello < 3:
            f = self.ambito(nodo)[1]
            valori = f.assegnati.get(nodo.id) if f and nodo.id not in f.parametri else None
            return bool(valori) and all(v is not None and self._entrato_o_nullo(v, livello + 1) for v in valori)
        return isinstance(nodo, ast.Constant) and nodo.value is None or isinstance(nodo, ast.Call) and dice_chi_e_entrato(self, nodo)

    def ruoli_del_ramo(self, prova, vero):
        """I ruoli che passano di qui: per il ruolo, e perche' il ramo vale solo per chi e' entrato o solo per il visitatore."""
        esito, lato = self.ruoli_se(prova, vero), implica(self, prova, vero)
        if lato == "fuori":
            return esito & {"visitatore"}
        dentro = lato == "dentro" or vero and isinstance(prova, ast.Name) and self._entrato_o_nullo(prova)
        return esito - {"visitatore"} if dentro else esito

    def ruoli_se(self, prova, vero, legami=None, livello=0):
        """I ruoli con cui la prova puo' avere questo esito. Tutti, se la prova non guarda il ruolo o non si legge."""
        tutti, legami = frozenset(RUOLI), legami or {}
        if livello > 8:
            return tutti
        if isinstance(prova, ast.UnaryOp) and isinstance(prova.op, ast.Not):
            return self.ruoli_se(prova.operand, not vero, legami, livello + 1)
        if isinstance(prova, ast.BoolOp):
            pezzi_ = [self.ruoli_se(x, vero, legami, livello + 1) for x in prova.values]
            return frozenset.intersection(*pezzi_) if isinstance(prova.op, ast.And) is vero else frozenset.union(*pezzi_)
        if isinstance(prova, ast.Compare) and len(prova.ops) == 1 and isinstance(prova.ops[0], (ast.Eq, ast.NotEq, ast.In, ast.NotIn)):
            scritto = prova.comparators[0]
            if isinstance(prova.ops[0], (ast.In, ast.NotIn)):
                valori = scritto.elts if isinstance(scritto, (ast.Tuple, ast.List, ast.Set)) else [None]
            else:
                valori = [scritto]
            nomi = [v.value if isinstance(v, ast.Constant) else None for v in valori]
            # "collaborator" non arriva mai: require_any_role lo chiama "studio". Un confronto cosi' non si interpreta.
            if any(n not in CODICE_RUOLI or n == "collaborator" for n in nomi) or not self.e_il_ruolo(prova.left, legami):
                return tutti
            scelti = frozenset(r for n in nomi for r in CODICE_RUOLI[n])
            return scelti if isinstance(prova.ops[0], (ast.Eq, ast.In)) is vero else tutti - scelti - {"visitatore"}
        if isinstance(prova, ast.Call):  # una domanda con una sola risposta scritta: return role != "studio" or ...
            f = self.funzione(prova.func)
            corpo = [x for x in f.nodo.body if not (isinstance(x, ast.Expr) and isinstance(x.value, ast.Constant))] if f and isinstance(f.nodo, ast.FunctionDef) else []
            if len(corpo) != 1 or not isinstance(corpo[0], ast.Return) or corpo[0].value is None or f.nodo.decorator_list or f.classe:
                return tutti
            suoi = {(f, p): (self.argomento(prova, f, p), legami) for p in f.parametri}
            return self.ruoli_se(corpo[0].value, vero, suoi, livello + 1)
        if isinstance(prova, ast.Constant):
            return tutti if bool(prova.value) is vero else frozenset()
        if isinstance(prova, ast.Name):  # puo = True, poi "if role == ...: puo = ...": ogni valore conta per i ruoli che ci arrivano
            f = self.ambito(prova)[1]
            valori = f.assegnati.get(prova.id, []) if f and prova.id not in f.parametri else []
            if valori and None not in valori and (f, prova.id) not in self._in_corso:
                self._in_corso.add((f, prova.id))
                esito = frozenset().union(*(self.ruoli_se(v, vero, legami, livello + 1) & self.ruoli_del_punto(v, frozenset({f})) for v in valori))
                self._in_corso.discard((f, prova.id))
                return esito
        return tutti

    def ruoli_del_punto(self, nodo, visti=frozenset()):
        """I ruoli per cui il codice puo' arrivare qui: le condizioni intorno, i return scritti prima e, se si conoscono tutte, le chiamate alla funzione."""
        _, funzione, catena = self.ambito(nodo)
        esito, precedente = frozenset(RUOLI), nodo
        if funzione is None:
            return esito
        # Dentro un try un errore puo' saltare la riga che cambia il valore.
        in_un_try = any(isinstance(x, ast.Try) and any(y is z for y in x.body for z in catena) for x in catena)
        for x in catena:
            if isinstance(x, ast.IfExp) and precedente is not x.test:
                esito &= self.ruoli_del_ramo(x.test, precedente is x.body)
            for nome in ("body", "orelse", "finalbody"):
                blocco = getattr(x, nome, None)
                if not isinstance(blocco, list) or not any(precedente is y for y in blocco):
                    continue
                if isinstance(x, ast.If):
                    esito &= self.ruoli_del_ramo(x.test, nome == "body")
                if not in_un_try:
                    esito &= self._ruoli_di_chi_resta(precedente, blocco)
                for y in itertools.takewhile(lambda z: z is not precedente, blocco):
                    if isinstance(y, ast.If) and not y.orelse and isinstance(y.body[-1], (ast.Return, ast.Raise)):
                        esito &= self.ruoli_del_ramo(y.test, False)
                    elif isinstance(y, (ast.Assign, ast.Expr)) and isinstance(y.value, ast.Call) and getattr(y.value.func, "id", "") == "require_any_role" and len(y.value.args) > 1:
                        nomi = [v.value if isinstance(v, ast.Constant) else None for v in getattr(y.value.args[1], "elts", [None])]
                        if all(n in CODICE_RUOLI for n in nomi):  # da qui in poi passano solo questi
                            esito &= frozenset(r for n in nomi for r in CODICE_RUOLI[n])
            if x is funzione.nodo:
                break
            precedente = x
        chiamate = self._solo_chiamata(funzione) if funzione not in visti else None
        if chiamate:
            esito &= frozenset().union(*(self.ruoli_del_punto(c, visti | {funzione}) for c in chiamate))
        return esito

    def _ruoli_di_chi_resta(self, istruzione, blocco):
        """I ruoli che trovano ancora il valore appena scritto: "bottone = A", poi "if utente: bottone = B" lo cambia prima che qualcuno lo legga."""
        tutti = frozenset(RUOLI)
        if not (isinstance(istruzione, ast.Assign) and len(istruzione.targets) == 1 and isinstance(istruzione.targets[0], ast.Name)):
            return tutti
        nome, dopo = istruzione.targets[0].id, blocco[next(n for n, y in enumerate(blocco) if y is istruzione) + 1:]

        def letto(nodi):
            return any(isinstance(z, ast.Name) and z.id == nome and not isinstance(z.ctx, ast.Store) or isinstance(z, (ast.Global, ast.Nonlocal, ast.FunctionDef, ast.Lambda)) for y in nodi for z in ast.walk(y))

        def resta(ramo):
            """I ruoli che escono da questo ramo con il valore di prima."""
            if any(isinstance(y, ast.Assign) and any(isinstance(t, ast.Name) and t.id == nome for t in y.targets) for y in ramo):
                return frozenset()
            return scelta(ramo[0]) if len(ramo) == 1 and isinstance(ramo[0], ast.If) else tutti

        def scelta(se):
            return self.ruoli_del_ramo(se.test, True) & resta(se.body) | self.ruoli_del_ramo(se.test, False) & resta(se.orelse)

        esito = tutti
        for y in dopo:
            if letto([y]):
                break
            if isinstance(y, ast.If):
                esito &= scelta(y)
        return esito

    def coppie(self, nodo, livello=0):
        """Le coppie (indirizzo, testo) di un elenco messo con * in una chiamata: scritto li', scelto da una condizione o tenuto in una variabile. None se non si leggono tutte."""
        if livello > 6 or nodo is None:
            return None
        if isinstance(nodo, ast.IfExp):
            gruppi = [self.coppie(x, livello + 1) for x in (nodo.body, nodo.orelse)]
        elif isinstance(nodo, (ast.Tuple, ast.List)):
            gruppi = [self.coppie(x.value, livello + 1) if isinstance(x, ast.Starred) else [x] if isinstance(x, ast.Tuple) and len(x.elts) == 2 else None for x in nodo.elts]
        elif isinstance(nodo, ast.Name):
            f = self.ambito(nodo)[1]
            valori = f.assegnati.get(nodo.id) if f and nodo.id not in f.parametri else None
            gruppi = [self.coppie(v, livello + 1) for v in valori or [None]]
        else:
            return None
        return None if None in gruppi else [x for g in gruppi for x in g]

    def chiamanti_per_nullo(self, funzione, nome, nullo):
        """Chi chiama "funzione" in modo che quel parametro sia None (o non lo sia), nel dubbio in entrambi i casi; None se non si puo' dire."""
        chiamate = self.chiamate.get(funzione, [])
        if not chiamate or nome in funzione.assegnati or any(not isinstance(c.genitore, ast.Call) or c.genitore.func is not c for c in self.citazioni[funzione]):
            return None
        esito = set()
        for c in chiamate:
            chi, valore = self.ambito(c)[1], self.argomento(c, funzione, nome)
            if chi is None or valore is None:
                return None
            if isinstance(valore, ast.Constant):
                risposta = {valore.value is None}
            elif isinstance(valore, ast.Name) and valore.id in chi.parametri and valore.id not in chi.assegnati and valore.id not in chi.predefiniti and any(
                    a.arg == valore.id and isinstance(a.annotation, ast.Name) and a.annotation.id in ("int", "str")
                    for a in (*chi.nodo.args.posonlyargs, *chi.nodo.args.args, *chi.nodo.args.kwonlyargs)):
                risposta = {False}
            else:
                risposta = {True, False}
            if nullo in risposta:
                esito.add(chi)
        return esito

    def con_parametro_pieno(self, funzione, nome, visti=()):
        """Le funzioni da cui si arriva a "funzione" con quel parametro forse pieno; None se non si puo' dire."""
        if (funzione, nome) in visti:
            return set()
        chiamate = self.chiamate.get(funzione, [])
        if not chiamate or any(not isinstance(c.genitore, ast.Call) or c.genitore.func is not c for c in self.citazioni[funzione]):
            return None
        esito = set()
        for c in chiamate:
            chi, valore = self.ambito(c)[1], self.argomento(c, funzione, nome)
            if chi is None or valore is None:
                return None
            if isinstance(valore, ast.Name) and valore.id in chi.parametri and valore.id not in chi.assegnati:
                sotto = self.con_parametro_pieno(chi, valore.id, (*visti, (funzione, nome)))
                esito |= {chi} if sotto is None else sotto
            elif not isinstance(valore, ast.Constant) or valore.value:
                esito.add(chi)
        return esito

    def origini(self, funzione, nome, destinazione, visti=()):
        """Chi chiama "funzione" passando questa destinazione in quel parametro, anche tramite altre funzioni; None se non si puo' dire."""
        chiamate = self.chiamate.get(funzione, [])
        if (funzione, nome) in visti or not chiamate or nome in funzione.assegnati or any(
                not isinstance(c.genitore, ast.Call) or c.genitore.func is not c for c in self.citazioni[funzione]):
            return None
        esito = set()
        for c in chiamate:
            chi, valore = self.ambito(c)[1], self.argomento(c, funzione, nome)
            if chi is None or valore is None:
                return None
            if isinstance(valore, ast.Name) and valore.id in chi.parametri:
                sotto = self.origini(chi, valore.id, destinazione, (*visti, (funzione, nome)))
                if sotto is None:  # chi la riceve da fuori: la destinazione resta il nome del parametro
                    sotto = {chi} if destinazione == din(valore.id) else set()
                esito |= sotto
            elif destinazione in {t for t, _ in self.risolvi(valore)}:
                esito.add(chi)
        return esito

    def nominata(self, funzione):
        """Vero se il nome della funzione e' scritto da qualche parte come testo."""
        nome = funzione.nome.rsplit(".", 1)[-1]
        return any(isinstance(x, ast.Constant) and x.value == nome for m in self.moduli.values() for x in m.nodi)

    def vuoto_per_il_visitatore(self, nodo):
        """Come puo_essere_vuoto(), ma senza i rami che valgono solo per chi e' entrato: "" if utente else "<a ...>" per il visitatore e' pieno."""
        if isinstance(nodo, ast.IfExp):
            return any(self.vuoto_per_il_visitatore(ramo) for ramo, vero in ((nodo.body, True), (nodo.orelse, False)) if implica(self, nodo.test, vero) != "dentro")
        return self.puo_essere_vuoto(nodo)

    def con_parametro_vuoto(self, funzione, nome, visti=(), visitatore=False):
        """Le funzioni da cui si arriva a "funzione" con quel parametro forse vuoto; None se non si puo' dire. Con "visitatore" conta solo chi non e' entrato."""
        if (funzione, nome) in visti:
            return set()
        chiamate = self.chiamate.get(funzione, [])
        if not chiamate or any(not isinstance(c.genitore, ast.Call) or c.genitore.func is not c for c in self.citazioni[funzione]):
            return None
        esito = set()
        for c in chiamate:
            chi, valore = self.ambito(c)[1], self.argomento(c, funzione, nome)
            if chi is None:
                return None
            if isinstance(valore, ast.Name) and valore.id in chi.parametri and valore.id not in chi.assegnati:
                sotto = self.con_parametro_vuoto(chi, valore.id, (*visti, (funzione, nome)), visitatore)
                if sotto is None:
                    return None
                esito |= sotto
            elif self.vuoto_per_il_visitatore(valore) if visitatore else self.puo_essere_vuoto(valore):
                esito.add(chi)
        return esito

    def funzioni_date(self, nodo, livello=0):
        """Le funzioni che un'espressione puo' indicare, seguendo parametri, attributi di self e valori restituiti."""
        if nodo is None or livello > 8:
            return set()
        f = self.funzione(nodo) if isinstance(nodo, (ast.Name, ast.Attribute)) else None
        if f:
            return {f}
        dove = self.ambito(nodo)[1]
        if isinstance(nodo, ast.Name):
            while dove and nodo.id not in dove.parametri and nodo.id not in dove.assegnati:
                dove = dove.padre
            valori = list(dove.assegnati.get(nodo.id, [])) if dove else []
            valori += [self.argomento(c, dove, nodo.id) for c in self.chiamate.get(dove, [])] if dove and nodo.id in dove.parametri else []
        elif isinstance(nodo, ast.Attribute) and getattr(nodo.value, "id", "") == "self":
            modulo, classe = self.ambito(nodo)[0], self.classe_di(dove)
            iniziale = modulo.funzioni.get(f"{classe}.__init__") if classe else None
            valori = iniziale.assegnati.get("self." + nodo.attr, []) if iniziale else []
        elif isinstance(nodo, ast.Call):
            chiamata = self.funzione(nodo.func)
            valori = [x.value for x in chiamata.nodi if isinstance(x, ast.Return)] if chiamata and not chiamata.nome.endswith("__init__") else []
        else:
            valori = []
        return {g for v in valori for g in self.funzioni_date(v, livello + 1)}

    def larghe(self, funzione):
        """Come riferimenti(), piu' ogni metodo e funzione che una chiamata non riconosciuta potrebbe usare."""
        if funzione not in self._larghe:
            esito = set(self.riferimenti(funzione))
            for x in itertools.chain.from_iterable(cammina(n) for n in funzione.nodo.body):
                if isinstance(x, ast.Attribute) and isinstance(x.ctx, ast.Load) and self.funzione(x) is None:
                    if isinstance(x.value, ast.Subscript) and (scelto := self._di_un_elenco(x.value, x.attr)):
                        esito.add(scelto)
                        continue
                    esito |= self.funzioni_date(x) or (set() if x.attr in METODI_COMUNI else set(self.metodi.get(x.attr, ())))
            self._larghe[funzione] = esito
        return self._larghe[funzione]

    def raggiunte_larghe(self, funzione):
        trovate, coda = {funzione}, [funzione]
        while coda:
            nuove = self.larghe(coda.pop()) - trovate
            trovate |= nuove
            coda += nuove
        return trovate

    # -- stringhe

    def unisci(self, parti, legami, livello=0):
        """Prodotto delle alternative di piu' pezzi (testo o nodo)."""
        esiti = [("", legami)]
        parti = [p.value if isinstance(p, ast.FormattedValue) else p for p in parti]
        for parte in parti:
            nuovi = []
            for testo, leg in esiti:
                for t, l2 in ([(parte, leg)] if isinstance(parte, str) else self.risolvi(parte, leg, livello + 1)):
                    if t == "" and testo.endswith("/") and not isinstance(parte, str):
                        t = din(codice_di(parte))  # segmento vuoto solo per un valore predefinito
                    if (testo + t, l2) not in nuovi:
                        nuovi.append((testo + t, l2))
            if len(nuovi) > MASSIMO:
                return [("".join(p if isinstance(p, str) else din(codice_di(p)) for p in parti), legami)]
            esiti = nuovi
        return esiti

    def risolvi(self, nodo, legami=None, livello=0):
        """Alternative [(testo, legami)]; cio' che non si risolve resta marcato."""
        legami = legami or {}
        ignoto = [(din(codice_di(nodo)), legami)]
        if livello > 12:
            return ignoto
        esito = None
        if isinstance(nodo, ast.Constant):
            return [("" if nodo.value is None else str(nodo.value), legami)]
        if isinstance(nodo, ast.JoinedStr):
            return self.unisci([v.value if isinstance(v, ast.Constant) else v for v in nodo.values], legami, livello)
        if isinstance(nodo, ast.FormattedValue):
            return self.risolvi(nodo.value, legami, livello + 1)
        if isinstance(nodo, ast.BinOp) and isinstance(nodo.op, ast.Add):
            return self.unisci([nodo.left, nodo.right], legami, livello)
        if isinstance(nodo, ast.IfExp):
            vero = legami.get(("prova", id(self.ambito(nodo)[1]), codice_di(nodo.test)))
            rami = [nodo.body] * (vero is not False) + [nodo.orelse] * (vero is not True)
            # "a if righe else b" e "c if righe else d" scelgono insieme, se "righe" non cambia mai.
            chiave = ("prova", id(self.ambito(nodo)[1]), codice_di(nodo.test)) if self._fissa(nodo.test) else None
            esito = []
            for r in rami:
                qui = self.suppone(nodo.test, r is nodo.body, {**legami, chiave: r is nodo.body} if chiave else legami)
                esito += self.risolvi(r, qui, livello + 1) if qui is not None else []
        elif isinstance(nodo, ast.BoolOp) and isinstance(nodo.op, ast.Or):
            # "x or ''" e "x or 0" sono ripieghi per un dato mancante, non destinazioni.
            utili = [v for v in nodo.values if not (isinstance(v, ast.Constant) and not v.value)]
            piena = next((i for i, v in enumerate(utili) if self._pieno(v, legami)), None)  # "slug or 'new'" dentro "if slug:"
            utili = utili if piena is None else utili[:piena + 1]
            esito = [x for v in utili for x in self.risolvi(v, legami, livello + 1) if x[0]]
        elif isinstance(nodo, ast.Call):
            nome = nodo.func.attr if isinstance(nodo.func, ast.Attribute) else getattr(nodo.func, "id", "")
            if nome in PASSANTI and len(nodo.args) >= 1:
                return self.risolvi(nodo.args[0], legami, livello + 1)
            f = self.funzione(nodo.func)
            if f and isinstance(f.nodo, ast.FunctionDef):
                if f in self.chiamate:
                    esito = self._valore_reso(nodo, f, legami, livello)
        elif isinstance(nodo, ast.Subscript) and isinstance(nodo.value, (ast.Tuple, ast.List)) and not isinstance(nodo.slice, ast.Slice):
            # ("Esplora", "Scopri")[i]: uno dei testi scritti
            if all(isinstance(x, ast.Constant) and isinstance(x.value, str) for x in nodo.value.elts):
                esito = [(x.value, legami) for x in nodo.value.elts]
        elif isinstance(nodo, ast.Subscript) and isinstance(nodo.value, ast.Name) and not isinstance(nodo.slice, ast.Constant):
            # CASE[modulo]: uno degli indirizzi scritti nel dizionario
            elenco_ = self._valori(nodo.value) or []
            scritti = elenco_[0].values if len(elenco_) == 1 and isinstance(elenco_[0], ast.Dict) and None not in elenco_[0].keys else []
            if scritti and all(isinstance(x, ast.Constant) and isinstance(x.value, str) and x.value.startswith("/") for x in scritti):
                esito = [(x.value, legami) for x in scritti]
        elif isinstance(nodo, ast.Name):
            esito = self._nome(nodo, legami, livello)
            if esito and self._pieno(nodo, legami):
                esito = [x for x in esito if x[0]] or esito
        elif isinstance(nodo, ast.Attribute):
            esito = self._attributo(nodo, legami, livello)
        if not esito:
            return ignoto
        unici = []
        for x in esito:
            if x not in unici:
                unici.append(x)
        return unici if len(unici) <= MASSIMO else ignoto

    def condizioni(self, nodo):
        """Prove certamente vere o false dove si trova il nodo: {chiave: bool}, piu' i fatti sulle variabili."""
        _, funzione, catena = self.ambito(nodo)
        esito, precedente = dict(self._fatti(nodo) or {}), nodo
        for x in catena:
            if funzione and x is funzione.nodo:
                break
            if isinstance(x, (ast.If, ast.IfExp)) and precedente is not x.test:
                corpo = x.body if isinstance(x.body, list) else [x.body]
                dentro = any(precedente is y for y in corpo)
                prove = x.test.values if dentro and isinstance(x.test, ast.BoolOp) and isinstance(x.test.op, ast.And) else [x.test]
                for p in prove:
                    vero = dentro
                    if isinstance(p, ast.UnaryOp) and isinstance(p.op, ast.Not):
                        p, vero = p.operand, not dentro
                    esito[("prova", id(funzione), codice_di(p))] = vero
                    if vero and isinstance(p, ast.Name) and dentro and isinstance(x, ast.If):
                        # "if b: b = f'<a>{b}</a>'": qui b e' ancora quella controllata, anche se poi cambia
                        prima = itertools.takewhile(lambda y: y is not precedente, corpo)
                        if not any(isinstance(n, ast.Name) and n.id == p.id and not isinstance(n.ctx, ast.Load) for y in prima for n in ast.walk(y)) \
                                and not isinstance(precedente, (ast.For, ast.AsyncFor, ast.While, ast.If, ast.With, ast.Try)):
                            esito.update({("pieno", id(n)): True for n in ast.walk(nodo) if isinstance(n, ast.Name) and n.id == p.id})
            precedente = x
        return esito

    def _pieno(self, nodo, legami):
        """Una variabile che qui non puo' essere vuota: il codice l'ha appena controllata e non la cambia mai."""
        return ("pieno", id(nodo)) in legami or self._fissa(nodo) and legami.get(("prova", id(self.ambito(nodo)[1]), nodo.id)) is True

    def _fissa(self, nodo):
        """Una variabile della funzione che riceve un valore una volta sola."""
        f = self.ambito(nodo)[1] if isinstance(nodo, ast.Name) else None
        return f is not None and self._scritture(f, nodo.id) + (nodo.id in f.parametri) == 1

    def _scritture(self, f, nome):
        """Quante volte la funzione, comprese quelle interne, assegna il nome: anche con un ciclo, un with o un import."""
        if f not in self._scritti:
            self._scritti[f] = Counter(x.id for x in f.nodi if isinstance(x, ast.Name) and not isinstance(x.ctx, ast.Load))
            self._scritti[f].update((a.asname or a.name).split(".")[0] for x in f.nodi if isinstance(x, (ast.Import, ast.ImportFrom)) for a in x.names)
            self._scritti[f].update(x.name for x in f.nodi if isinstance(x, ast.ExceptHandler) and x.name)
        return self._scritti[f][nome]

    def _costante_nel_giro(self, nodo):
        """Funzione della variabile, se vale lo stesso per tutta la chiamata: un parametro mai riscritto."""
        f = self.ambito(nodo)[1] if isinstance(nodo, ast.Name) else None
        return f if f is not None and nodo.id in f.parametri and not self._scritture(f, nodo.id) else None

    def _confronto(self, prova):
        """(funzione, nome, valori, uguale) per "nome == 'x'", "nome in ('x', 'y')" e i loro contrari."""
        if not isinstance(prova, ast.Compare) or len(prova.ops) != 1:
            return None
        f, altro, op = self._costante_nel_giro(prova.left), prova.comparators[0], prova.ops[0]
        voci = [altro] if isinstance(op, (ast.Eq, ast.NotEq)) else altro.elts if isinstance(op, (ast.In, ast.NotIn)) and isinstance(altro, (ast.Tuple, ast.List, ast.Set)) else None
        if f is None or voci is None or not all(isinstance(v, ast.Constant) and isinstance(v.value, str) for v in voci):
            return None
        return f, prova.left.id, frozenset(v.value for v in voci), isinstance(op, (ast.Eq, ast.In))

    @staticmethod
    def _aggiungi(legami, chiave, ammessi, esclusi):
        """I legami con quel fatto in piu', o None se contraddice cio' che si sa gia'."""
        prima, fuori = legami.get(chiave, (None, frozenset()))
        fuori = fuori | esclusi
        ammessi = prima if ammessi is None else ammessi if prima is None else ammessi & prima
        ammessi = None if ammessi is None else ammessi - fuori
        return None if ammessi is not None and not ammessi else {**legami, chiave: (ammessi, fuori)}

    def _giro(self, nodo):
        """(elenco, posto, ciclo) se il nome e' la variabile di un ciclo scritto intorno a lui; None altrimenti."""
        modulo, _, catena = self.ambito(nodo)
        precedente = nodo
        for antenato in catena:
            cicli = []
            if isinstance(antenato, (ast.ListComp, ast.GeneratorExp, ast.SetComp, ast.DictComp)):
                cicli = [(g.target, g.iter) for g in antenato.generators if g.iter is not precedente]
            elif isinstance(antenato, (ast.For, ast.AsyncFor)) and precedente is not antenato.iter:
                cicli = [(antenato.target, antenato.iter)]
            for bersaglio, sorgente in cicli:
                percorso = self._posizione(bersaglio, nodo.id)
                if percorso is not None:
                    return sorgente, percorso, antenato
            if modulo and antenato in modulo.di_nodo:
                break
            precedente = antenato
        return None

    def _giri_veri(self, prova):
        """(elenco, giri in cui e' vera, tutti i giri) per "k == 'wine'" dentro "for k, v in VOCI.items()": None se un valore non e' scritto nel codice."""
        if not isinstance(prova, ast.Compare) or len(prova.ops) != 1 or not isinstance(prova.left, ast.Name):
            return None
        altro, op = prova.comparators[0], prova.ops[0]
        valori = [altro] if isinstance(op, (ast.Eq, ast.NotEq)) else altro.elts if isinstance(op, (ast.In, ast.NotIn)) and isinstance(altro, (ast.Tuple, ast.List, ast.Set)) else None
        if valori is None or not all(isinstance(v, ast.Constant) and isinstance(v.value, str) for v in valori) or not (g := self._giro(prova.left)):
            return None
        sorgente, percorso, ciclo = g
        f = self.ambito(prova.left)[1]
        if isinstance(ciclo, (ast.For, ast.AsyncFor)) and (f is None or self._scritture(f, prova.left.id) != 1):
            return None  # il ciclo potrebbe cambiarla prima della prova
        visti = []
        for x in self.voci(sorgente) or ():
            for p in percorso:
                x = x.elts[p] if isinstance(x, (ast.Tuple, ast.List)) and p < len(x.elts) else None
            if not isinstance(x, ast.Constant) or not isinstance(x.value, str):
                return None
            visti.append(x.value)
        uguale = isinstance(op, (ast.Eq, ast.In))
        return (sorgente, frozenset(i for i, x in enumerate(visti) if (x in {v.value for v in valori}) is uguale), frozenset(range(len(visti)))) if visti else None

    @staticmethod
    def _togli_giri(legami, elenco, fuori, tutti):
        """I legami senza quei giri del ciclo; None se non ne resta nessuno, o non quello che si sta guardando."""
        fuori = fuori | legami.get(("fuori", elenco), (frozenset(),))[0]
        restano, chiave = tutti - fuori, ("ciclo", elenco)
        if not restano or legami.get(chiave, min(restano)) not in restano:
            return None
        return {**legami, ("fuori", elenco): (fuori, tutti), **({chiave: min(restano)} if len(restano) == 1 else {})}

    def suppone(self, prova, vero, legami):
        """I legami validi se la prova da' quel risultato; None se non puo' darlo."""
        if isinstance(prova, ast.UnaryOp) and isinstance(prova.op, ast.Not):
            return self.suppone(prova.operand, not vero, legami)
        if isinstance(prova, ast.BoolOp) and isinstance(prova.op, ast.And) == vero:
            for p in prova.values:
                legami = self.suppone(p, vero, legami)
                if legami is None:
                    return None
            return legami
        if g := self._giri_veri(prova):
            return self._togli_giri(legami, id(g[0]), g[2] - g[1] if vero else g[1], g[2])
        if (c := self._confronto(prova)) is None:
            return legami
        f, nome, valori, uguale = c
        return self._aggiungi(legami, ("fatto", id(f.nodo), nome), valori if uguale == vero else None, frozenset() if uguale == vero else valori)

    def _fatti(self, nodo):
        """Cio' che e' certo dove si trova il nodo: dentro un if, e dopo un if che finisce sempre con return o raise."""
        _, funzione, catena = self.ambito(nodo)
        legami, precedente = {}, nodo
        for x in catena:
            if isinstance(x, (ast.If, ast.IfExp)) and precedente is not x.test:
                corpo = x.body if isinstance(x.body, list) else [x.body]
                legami = legami if legami is None else self.suppone(x.test, any(precedente is y for y in corpo), legami)
            for blocco in (getattr(x, c, None) for c in ("body", "orelse", "finalbody")):
                if isinstance(blocco, list) and any(precedente is y for y in blocco):
                    for y in itertools.takewhile(lambda y: y is not precedente, blocco):
                        if isinstance(y, ast.If) and not y.orelse and isinstance(y.body[-1], (ast.Return, ast.Raise)) and legami is not None:
                            legami = self.suppone(y.test, False, legami)
            if funzione and x is funzione.nodo:
                break
            precedente = x
        return legami

    def _fondi(self, legami, altri):
        """Unisce cio' che si sa da due punti; None se si contraddicono."""
        for k, v in (altri or {}).items():
            legami = self._aggiungi(legami, k, *v) if k[0] == "fatto" else self._togli_giri(legami, k[1], *v) if k[0] == "fuori" else {**legami, k: v}
            if legami is None:
                return None
        return None if altri is None else legami

    def _valore_reso(self, chiamata, f, legami, livello):
        """Cio' che una funzione restituisce, saltando i return che i valori passati da chi chiama escludono."""
        ritorni = [x for x in f.nodi if isinstance(x, ast.Return) and x.value is not None]
        interni = {k: v for k, v in legami.items() if k[:2] != ("fatto", id(f.nodo))}
        interni[("chiamata", id(f.nodo))] = self.chiamate[f].index(chiamata)
        nomi = {}  # parametro -> variabile di chi chiama
        for p in f.parametri:
            valore = self.argomento(chiamata, f, p)
            if isinstance(valore, ast.Constant) and isinstance(valore.value, str):
                interni[("fatto", id(f.nodo), p)] = frozenset([valore.value]), frozenset()
            elif g := self._costante_nel_giro(valore):
                nomi[p] = ("fatto", id(g.nodo), valore.id)
                if nomi[p] in legami:
                    interni[("fatto", id(f.nodo), p)] = legami[nomi[p]]
        esito = []
        for r in ritorni:
            qui = self._fondi(interni, self._fatti(r))
            for t, dopo in self.risolvi(r.value, qui, livello + 1) if qui is not None else ():
                fuori = legami
                for p, chiave in nomi.items():  # chi chiama sa ora quanto vale la sua variabile
                    sa = dopo.get(("fatto", id(f.nodo), p))
                    fuori = self._aggiungi(fuori, chiave, *sa) if sa and fuori is not None else fuori
                if fuori is not None:
                    esito.append((t, fuori))
        return esito

    def _arriva(self, valore, nodo, f):
        """Falso se l'assegnazione viene di sicuro dopo l'uso: piu' in basso, senza un ciclo che torni indietro."""
        if valore is None or self.ambito(nodo)[1] is not f or self.ambito(valore)[1] is not f:
            return True
        catena = self.ambito(nodo)[2]
        intorno = {id(x) for x in self.ambito(valore)[2]}
        if any(isinstance(x, (ast.For, ast.AsyncFor, ast.While)) and id(x) in intorno for x in catena):
            return True
        if any(x is valore for x in (nodo, *catena)):  # b = f"{b}": il valore nuovo nasce dal vecchio
            return False
        return (valore.lineno, valore.col_offset) < (nodo.lineno, nodo.col_offset)

    def _alternative(self, nodi, legami, livello):
        if not nodi or any(n is None for n in nodi):
            return None
        return [x for n in nodi for x in self.risolvi(n, legami, livello + 1)]

    def _nome(self, nodo, legami, livello):
        modulo, funzione, _ = self.ambito(nodo)
        if g := self._giro(nodo):
            return self._ciclo(g[0], g[1], legami, livello)
        f = funzione
        while f:
            if nodo.id in f.varargs:
                return None
            valori = [v for v in f.assegnati.get(nodo.id, ()) if self._arriva(v, nodo, f)]
            if nodo.id in f.parametri:
                esito = self._parametro(f, nodo.id, legami, livello)
                if valori:
                    altri = self._alternative(valori, legami, livello)
                    esito = esito + altri if esito and altri else None
                return esito
            if valori:
                # La stessa variabile, usata per l'indirizzo e per il testo, ha un valore solo.
                chiave = ("valore", id(f.nodo), nodo.id)
                if chiave in legami:
                    return [(legami[chiave], legami)]
                esito = self._alternative(valori, legami, livello)
                return [(x, {**l, chiave: x}) for x, l in esito] if len(valori) == 1 and esito and len(esito) > 1 else esito
            f = f.padre
        return self._globale(modulo.nome, nodo.id, legami, livello) if modulo else None

    def _globale(self, modulo, nome, legami, livello, giri=0):
        m = self.moduli.get(modulo)
        if m is None or giri > 5:
            return None
        if nome in m.assegnati:
            return self._alternative(m.assegnati[nome], legami, livello)
        if nome in m.importati and m.importati[nome][1]:
            return self._globale(*m.importati[nome], legami, livello, giri + 1)
        return None

    def _attributo(self, nodo, legami, livello):
        modulo, funzione, _ = self.ambito(nodo)
        if not isinstance(nodo.value, ast.Name):
            return None
        if nodo.value.id == "self":
            classe = self.classe_di(funzione)
            iniziale = modulo.funzioni.get(f"{classe}.__init__") if classe else None
            valori = iniziale.assegnati.get("self." + nodo.attr) if iniziale else None
            return self._alternative(valori, legami, livello)
        base = self.oggetto(nodo.value)
        return self._globale(base.nome, nodo.attr, legami, livello) if isinstance(base, Modulo) else None

    def _parametro(self, f, nome, legami, livello):
        chiamate = self.chiamate.get(f, [])
        chiave = ("chiamata", id(f.nodo))
        indici = [legami[chiave]] if chiave in legami else range(len(chiamate))
        esito = []
        for i in indici:
            arg = self.argomento(chiamate[i], f, nome)
            if arg is None:
                return None
            if chiamate[i] not in self._condizioni:
                self._condizioni[chiamate[i]] = self.condizioni(chiamate[i])
            qui = self._fondi(legami, self._condizioni[chiamate[i]])
            esito += self.risolvi(arg, {**qui, chiave: i}, livello + 1) if qui is not None else []
        return esito

    @staticmethod
    def _posizione(bersaglio, nome):
        if isinstance(bersaglio, ast.Name):
            return () if bersaglio.id == nome else None
        if isinstance(bersaglio, (ast.Tuple, ast.List)):
            for i, x in enumerate(bersaglio.elts):
                sotto = Progetto._posizione(x, nome)
                if sotto is not None:
                    return (i, *sotto)
        return None

    def _ciclo(self, sorgente, percorso, legami, livello):
        voci = self.voci(sorgente)
        if not voci:
            return None
        chiave, esito = ("ciclo", id(sorgente)), []
        esclusi = legami.get(("fuori", id(sorgente)), (frozenset(),))[0]
        for i in ([legami[chiave]] if chiave in legami else [n for n in range(len(voci)) if n not in esclusi]):
            x = voci[i]
            for p in percorso:
                x = x.elts[p] if isinstance(x, (ast.Tuple, ast.List)) and p < len(x.elts) else None
            if x is None or isinstance(x, ast.Starred):
                return None
            esito += self.risolvi(x, {**legami, chiave: i}, livello + 1)
        return esito

    def voci(self, nodo, giri=0):
        """Elementi di un elenco letterale, anche se passa da una variabile."""
        if giri > 5 or nodo is None:
            return None
        if isinstance(nodo, (ast.List, ast.Tuple, ast.Set)):
            return nodo.elts
        if isinstance(nodo, ast.Dict):
            return None if None in nodo.keys else nodo.keys
        if isinstance(nodo, ast.Call):
            if isinstance(nodo.func, ast.Attribute) and nodo.func.attr == "items" and not nodo.args:
                valori = self._valori(nodo.func.value)
                if valori and all(isinstance(v, ast.Dict) and None not in v.keys for v in valori):
                    return [ast.Tuple(elts=[k, x], ctx=ast.Load()) for v in valori for k, x in zip(v.keys, v.values)]
            if getattr(nodo.func, "id", "") in ("list", "tuple", "sorted") and nodo.args:
                return self.voci(nodo.args[0], giri + 1)
            return None
        if isinstance(nodo, ast.Name):
            valori = self._valori(nodo)
            gruppi = [self.voci(v, giri + 1) for v in valori or [None]]
            if any(g is None for g in gruppi):
                return None
            _, funzione, _ = self.ambito(nodo)
            aggiunte = funzione.aggiunte.get(nodo.id, []) if funzione else []
            return [x for g in gruppi for x in g] + aggiunte
        return None

    def voci_possibili(self, nodo, giri=0):
        """Come voci(); se un'opzione sceglie fra due elenchi scritti nel codice, tutte quelle di entrambi.

        Vale anche per una funzione senza argomenti, se ogni suo return e' un elenco scritto nel codice.
        """
        if giri > 5 or nodo is None:
            return None
        if isinstance(nodo, ast.IfExp):
            rami = [nodo.body, nodo.orelse]
        elif isinstance(nodo, ast.Call) and not nodo.args and not nodo.keywords and (f := self.funzione(nodo.func)):
            if f.parametri or f.varargs or f.nodo.decorator_list or not isinstance(f.nodo, ast.FunctionDef):
                return None
            rami = [x.value for x in f.nodi if isinstance(x, ast.Return)] or [None]
        elif isinstance(nodo, ast.Name) and self.voci(nodo) is None:
            rami = self._valori(nodo) or [None]
        else:
            return self.voci(nodo)
        gruppi = [self.voci_possibili(r, giri + 1) for r in rami]
        return None if None in gruppi else [x for g in gruppi for x in g]

    def _valori(self, nodo, giri=0):
        if isinstance(nodo, ast.Dict):
            return [nodo]
        if not isinstance(nodo, ast.Name):
            return None
        modulo, funzione, _ = self.ambito(nodo)
        while funzione:
            if nodo.id in funzione.parametri or nodo.id in funzione.varargs:
                return None
            if nodo.id in funzione.assegnati:
                return funzione.assegnati[nodo.id]
            funzione = funzione.padre
        nome = nodo.id
        while modulo and giri < 6:
            if nome in modulo.assegnati:
                return modulo.assegnati[nome]
            base, nome = modulo.importati.get(nome, (None, None))
            modulo, giri = self.moduli.get(base) if nome else None, giri + 1
        return None

    def letterali(self, nodo, livello=0):
        """Valori scritti nel codice (testi, dizionari, oggetti creati) che un'espressione puo' indicare; None se non e' certo.

        GUIDES[lang]["title"] indica uno dei titoli: l'indice variabile vale per tutte le chiavi.
        """
        if livello > 12 or nodo is None:
            return None
        if isinstance(nodo, (ast.Dict, ast.Constant, ast.Tuple)):
            return [nodo]

        def tutti(nodi):
            gruppi = [self.letterali(n, livello + 1) for n in nodi]
            return None if not gruppi or None in gruppi else [x for g in gruppi for x in g]

        def valori(base, chiave=None):
            contenitori = self.letterali(base, livello + 1)
            if not contenitori or not all(isinstance(c, ast.Dict) and None not in c.keys for c in contenitori):
                return None
            return tutti([v for c in contenitori for k, v in zip(c.keys, c.values) if chiave is None or getattr(k, "value", None) == chiave])

        def chiave(indice):
            return indice.value if isinstance(indice, ast.Constant) else None

        def elemento(contenitori, i):
            """Il pezzo numero i di ogni tupla, se tutte lo hanno."""
            if not contenitori or not all(isinstance(x, ast.Tuple) and i < len(x.elts) and not any(isinstance(y, ast.Starred) for y in x.elts) for x in contenitori):
                return None
            return tutti([x.elts[i] for x in contenitori])

        if isinstance(nodo, ast.Subscript):
            i = chiave(nodo.slice)
            return valori(nodo.value, i) or (elemento(self.letterali(nodo.value, livello + 1), i) if type(i) is int and i >= 0 else None)
        if isinstance(nodo, ast.Call):
            if isinstance(nodo.func, ast.Attribute) and nodo.func.attr == "get" and len(nodo.args) == 2:
                trovati, altrimenti = valori(nodo.func.value, chiave(nodo.args[0])), self.letterali(nodo.args[1], livello + 1)
                return trovati + altrimenti if trovati and altrimenti else None
            return [nodo] if isinstance(nodo.func, ast.Name) and nodo.keywords and not nodo.args else None  # Etichette(titolo="...")
        modulo, funzione, catena = self.ambito(nodo)
        if isinstance(nodo, ast.Attribute):
            if isinstance(nodo.value, ast.Name) and nodo.value.id == "self":
                classe = self.classe_di(funzione)
                iniziale = modulo.funzioni.get(f"{classe}.__init__") if classe else None
                return tutti(iniziale.assegnati.get("self." + nodo.attr, [])) if iniziale else None
            base = self.oggetto(nodo.value) if isinstance(nodo.value, ast.Name) else None
            if isinstance(base, Modulo):
                return tutti(base.assegnati.get(nodo.attr, []))
            creati = self.letterali(nodo.value, livello + 1)
            if not creati or not all(isinstance(x, ast.Call) for x in creati):
                return None
            return tutti([next((k.value for k in x.keywords if k.arg == nodo.attr), None) for x in creati])
        if not isinstance(nodo, ast.Name):
            return None
        for antenato in catena:
            if isinstance(antenato, (ast.ListComp, ast.GeneratorExp)):
                for g in antenato.generators:
                    posto = self._posizione(g.target, nodo.id)
                    if posto is None:
                        continue
                    if getattr(getattr(g.iter, "func", None), "id", "") == "enumerate" and posto[:1] == (1,) and len(g.iter.args) in (1, 2):
                        trovati = self.voci(g.iter.args[0])  # for numero, (chiave, nome) in enumerate(VOCI, 1)
                        for i in posto[1:]:
                            trovati = elemento(trovati, i)
                        return trovati
                    if getattr(getattr(g.iter, "func", None), "id", "") == "enumerate" and posto == (0,) and all(isinstance(a, ast.Constant) for a in g.iter.args[1:]):
                        inizio, giri = g.iter.args[1].value if len(g.iter.args) == 2 else 0, self.voci(g.iter.args[0])
                        return [ast.Constant(inizio + i) for i in range(len(giri))] if giri and type(inizio) is int and not g.iter.keywords else None
                    # solo "for chiave, valore in DIZIONARIO.items()", con il valore anche diviso in piu' nomi
                    if not (isinstance(g.iter, ast.Call) and getattr(g.iter.func, "attr", "") == "items" and not g.iter.args and posto[:1] == (1,)):
                        return None
                    trovati = valori(g.iter.func.value)
                    for i in posto[1:]:
                        if not trovati or not all(isinstance(x, ast.Tuple) and i < len(x.elts) for x in trovati):
                            return None
                        trovati = tutti([x.elts[i] for x in trovati])
                    return trovati
            if funzione and antenato is funzione.nodo:
                break
        f = funzione
        while f and nodo.id not in f.assegnati:
            if nodo.id in f.parametri:
                return tutti([self.argomento(x, f, nodo.id) for x in self.chiamate.get(f, [])])
            f = f.padre
        if f and (diviso := self._diviso(f, nodo.id)):  # percorso, testo, nota = VOCI[chiave]
            return elemento(self.letterali(diviso[0], livello + 1), diviso[1])
        return tutti(self._valori(nodo) or [None])

    def _diviso(self, f, nome):
        """(valore, posto) se il nome nasce una volta sola, da "a, b = valore"."""
        if self._scritture(f, nome) != 1:
            return None
        return next(((x.value, i) for x in f.nodi if isinstance(x, ast.Assign) and len(x.targets) == 1 and isinstance(x.targets[0], ast.Tuple)
                     for i, y in enumerate(x.targets[0].elts) if isinstance(y, ast.Name) and y.id == nome), None)

    def testi_noti(self, nodo):
        """Tutti i testi che un pezzo dinamico puo' mostrare, se vengono da un dizionario scritto nel codice."""
        nodo = nodo.value if isinstance(nodo, ast.FormattedValue) else nodo
        while (isinstance(nodo, ast.Call) and nodo.args
               and (getattr(nodo.func, "attr", "") or getattr(nodo.func, "id", "")) in PASSANTI):
            nodo = nodo.args[0]
        if isinstance(nodo, ast.IfExp):  # {"✓" if fatto else numero}
            return {k: v for ramo in (nodo.body, nodo.orelse) for k, v in self.testi_noti(ramo).items()}
        nodi = self.letterali(nodo) if isinstance(nodo, (ast.Subscript, ast.Name, ast.Attribute)) else None
        if not nodi or not all(isinstance(n, ast.Constant) and type(n.value) in (str, int) for n in nodi):
            return {}
        return {din(codice_di(nodo)): sorted({str(n.value) for n in nodi})}

    def testi_del_giro(self, nodo, legami):
        """Come testi_noti(), per v[0] dentro "for k, v in VOCI.items()": il solo testo del giro che ha dato la destinazione."""
        nodo = nodo.value if isinstance(nodo, ast.FormattedValue) else nodo
        if not (isinstance(nodo, ast.Subscript) and isinstance(nodo.value, ast.Name) and isinstance(nodo.slice, ast.Constant) and type(nodo.slice.value) is int):
            return {}
        for ciclo in self.ambito(nodo)[2]:
            if isinstance(ciclo, (ast.FunctionDef, ast.AsyncFunctionDef)):
                break
            for g in getattr(ciclo, "generators", ()) if isinstance(ciclo, (ast.ListComp, ast.GeneratorExp)) else ():
                posto = self._posizione(g.target, nodo.value.id)
                if posto is None:
                    continue
                voci, giro = self.voci(g.iter), legami.get(("ciclo", id(g.iter)))
                x = voci[giro] if voci and giro is not None and giro < len(voci) else None
                for i in (*posto, nodo.slice.value):
                    x = x.elts[i] if isinstance(x, (ast.Tuple, ast.List)) and 0 <= i < len(x.elts) and not any(isinstance(y, ast.Starred) for y in x.elts) else None
                return {din(codice_di(nodo)): [x.value]} if isinstance(x, ast.Constant) and isinstance(x.value, str) else {}
        return {}

    def nomi_accessibili(self, attributo, testo):
        """I nomi scritti in un attributo dinamico come ' aria-label="{dettagli}"': elenchi di pezzi, con None al posto del testo visibile.

        "testo" e' la variabile mostrata nel pulsante. [] se l'attributo non si legge per intero; un elenco vuoto fra
        i risultati vuol dire che il nome puo' mancare.
        """
        def nome(n):
            n = n.value if isinstance(n, ast.FormattedValue) else n
            while isinstance(n, ast.Call) and len(n.args) == 1 and not n.keywords and getattr(n.func, "id", "") in PASSANTI:
                n = n.args[0]
            return n if isinstance(n, ast.Name) else None

        attributo, testo = nome(attributo), nome(testo)
        f = self.ambito(attributo)[1] if attributo else None
        if f is None or attributo.id in f.parametri or None in f.assegnati.get(attributo.id, [None]):
            return []
        esito = []
        for valore in f.assegnati[attributo.id]:
            if isinstance(valore, ast.Constant) and valore.value == "":
                esito.append([])
                continue
            parti = valore.values if isinstance(valore, ast.JoinedStr) else []
            forma = [p.value if isinstance(p, ast.Constant) else None for p in parti]
            dettagli = nome(parti[1]) if forma == [' aria-label="', None, '"'] else None
            if dettagli is None or dettagli.id in f.parametri:
                return []
            scritti = [x for x in f.nodi if isinstance(x, (ast.Assign, ast.AugAssign))
                       and any(isinstance(y, ast.Name) and y.id == dettagli.id for y in (x.targets if isinstance(x, ast.Assign) else [x.target]))]
            if len(scritti) != self._scritture(f, dettagli.id) or [type(x) for x in scritti[:1]] != [ast.Assign] or any(
                    not isinstance(x.value, ast.JoinedStr) or isinstance(x, ast.AugAssign) != (i > 0) or isinstance(x, ast.AugAssign) and not isinstance(x.op, ast.Add)
                    for i, x in enumerate(scritti)):
                return []
            uguale = testo is not None and all(v is None or v.lineno < scritti[0].lineno for v in f.assegnati.get(testo.id, []))
            pezzi_ = [[v.value if isinstance(v, ast.Constant) else None if uguale and (n := nome(v)) and n.id == testo.id else din(codice_di(v.value))
                       for v in x.value.values] for x in scritti]
            for scelte in itertools.product((False, True), repeat=len(scritti) - 1):  # ogni aggiunta con += puo' esserci o no
                esito.append([p for c, blocco in zip((True, *scelte), pezzi_) if c for p in blocco])
        return esito

    def scritte(self, funzione, testo):
        """Parole che questo testo dinamico puo' mostrare: quelle scritte nella funzione, in cio' che usa, nelle costanti
        del modulo e, se il testo dipende da un parametro, in chi la chiama."""
        parametri, f = set(), funzione
        while f:
            parametri |= {*f.parametri, *f.varargs}
            f = f.padre
        chiave = funzione, bool(parametri & set(re.findall(r"\w+", " ".join(DIN.findall(testo)))))
        if chiave not in self._scritte:
            chiamanti = [self.ambito(c)[1] for c in self.chiamate.get(funzione, [])] if chiave[1] else []
            vicine = {funzione, *self.raggiunte(funzione, 3), *chiamanti} - {None}
            nodi = [f.nodo for f in vicine] + (self._dove_nascono(self._errori_ricevuti(funzione)) if chiave[1] else []) + [v for valori in funzione.modulo.assegnati.values() for v in valori if v is not None]
            testi = set()
            for x in itertools.chain.from_iterable(map(cammina, nodi)):
                if isinstance(x, ast.JoinedStr):
                    testi.add("".join(v.value if isinstance(v, ast.Constant) else VARIABILE for v in x.values))
                elif isinstance(x, ast.Constant) and isinstance(x.value, str) and not isinstance(getattr(x, "genitore", None), ast.JoinedStr):
                    testi.add(x.value)
            # Solo etichette: gli altri testi sono HTML, SQL o indirizzi.
            self._scritte[chiave] = sorted({s for s in map(compatta, testi) if 0 < len(s) <= 160 and "<" not in s})
        return self._scritte[chiave]

    def cita_csrf(self, nodo, livello=0):
        """Vero se l'espressione inserisce, anche tramite funzioni, il token CSRF."""
        if nodo is None or livello > 5:
            return False
        for x in ast.walk(nodo):
            nome = x.id if isinstance(x, ast.Name) else x.attr if isinstance(x, ast.Attribute) else ""
            if "csrf" in nome.lower():
                return True
            if isinstance(x, ast.Constant) and isinstance(x.value, str) and "csrf_token" in x.value:
                return True
            if not nome:
                continue
            f = self.funzione(x)
            if f:
                if any(self.nomina(g, CSRF_NOMI) for g in self.raggiunte(f, 3)):
                    return True
            elif isinstance(x, ast.Name):
                _, funzione, _ = self.ambito(x)
                while funzione:
                    valori = list(funzione.assegnati.get(x.id, []))
                    if x.id in funzione.parametri:
                        valori += [self.argomento(c, funzione, x.id) for c in self.chiamate.get(funzione, [])]
                    if valori:
                        if any(v is not None and v is not nodo and self.cita_csrf(v, livello + 1) for v in valori):
                            return True
                        break
                    funzione = funzione.padre
        return False

    @staticmethod
    def nomina(funzione, nomi):
        return any((x.id if isinstance(x, ast.Name) else x.attr if isinstance(x, ast.Attribute) else None) in nomi
                   for x in funzione.nodi)


# --------------------------------------------------------------------------- HTML


class LettoreHTML(HTMLParser):
    """Raccoglie link, pulsanti e moduli di un frammento, con il modulo che li contiene."""

    def __init__(self, testo, modulo_esterno=None):
        super().__init__(convert_charrefs=True)
        self.elementi, self.moduli, self.modulo = [], [], modulo_esterno
        self.aperti, self.script, self.segni, self.avvii = [], None, {}, 0
        self.scritti = []
        self.luoghi = {}  # pezzo dinamico -> tag aperti nel punto in cui viene scritto
        self.pila, self.posti = [], []  # i tag aperti e tutti quelli letti, per sapere dove sta un pulsante
        self.feed(testo)
        self.close()
        for nodo in self.pila:  # si chiude in un'altra stringa: dentro puo' esserci altro
            nodo["aperto"] = True

    def handle_starttag(self, tag, attributi):
        a = {k: (v if v is not None else "") for k, v in attributi}
        if tag in ("a", "area", "button", "form"):
            self.avvii += 1
        for n in SEGNO.findall(" ".join(f"{k}={v}" for k, v in attributi)):
            self._segno(n)
        posto = self._posto(tag, a)
        base = {"tag": tag, "attributi": a, "testo": "", "grezzo": self.get_starttag_text(), "modulo": self.modulo, "posto": posto}
        if tag == "form":
            self.modulo = {**base, "tipo": "modulo", "segni": [], "campi": [], "chiuso": False, "testo_pulsante": []}
            self.elementi.append(self.modulo)
        elif tag in ("a", "area"):
            self._apri({**base, "tipo": "link"}, tag)
        elif tag == "button":
            tipo = a.get("type", "submit").lower()
            self._apri({**base, "tipo": "pulsante" if tipo in ("button", "reset") else "pulsante di invio"}, tag)
        elif tag == "input":
            if self.modulo:
                self.modulo["campi"].append(a.get("name", ""))
            if a.get("type", "").lower() in ("submit", "image", "button"):
                self.elementi.append({**base, "tipo": "pulsante" if a["type"].lower() == "button" else "pulsante di invio",
                                      "testo": a.get("value") or a.get("alt", "")})
        elif tag == "script":
            self.script = {**base, "testo": ""}
        for k, v in a.items():
            if k.startswith("hx-") and k[3:] in ("get", "post", "put", "patch", "delete"):
                self.elementi.append({**base, "tipo": "richiesta htmx", "metodo": k[3:].upper(), "destinazione": v})
            elif k.startswith("on"):
                self.scritti.append((v, self.get_starttag_text()))

    def _posto(self, tag, attributi):
        """Tag, id e classi scritti nel codice, con i contenitori letti finora; una parte dinamica rende il resto incerto."""
        ignoti = any(SEGNO.search(k) or DIN.search(k) for k in attributi)
        # Se un attributo e' scritto due volte vale il primo: uno sconosciuto che viene dopo non cambia la classe.
        prima = list(attributi)[:next((i for i, k in enumerate(attributi) if SEGNO.search(k) or DIN.search(k)), len(attributi))]
        classi = DIN.sub("\ue010", SEGNO.sub("\ue010", attributi.get("class", ""))).split()
        nome = attributi.get("id", "")
        nodo = {"tag": tag, "id": None if ignoti and "id" not in prima or SEGNO.search(nome) or DIN.search(nome) else nome, "classi": [c for c in classi if "\ue010" not in c],
                "intere": not (ignoti and "class" not in prima) and not any("\ue010" in c for c in classi), "sopra": list(self.pila), "aperto": False}
        self.posti.append(nodo)
        if tag not in SENZA_CHIUSURA and tag not in ("html", "body"):  # la spia annota solo cio' che sta nel corpo
            self.pila.append(nodo)
        return nodo

    def _apri(self, elemento, tag):
        self.elementi.append(elemento)
        self.aperti.append((tag, elemento))

    def _segno(self, n):
        self.segni[int(n)] = self.modulo
        if self.modulo:
            self.modulo.setdefault("segni", []).append(int(n))

    def handle_endtag(self, tag):
        for i in range(len(self.pila) - 1, -1, -1):
            if self.pila[i]["tag"] == tag:
                del self.pila[i:]
                break
        if tag == "form" and self.modulo:
            self.modulo["chiuso"], self.modulo = True, None
        elif tag == "script" and self.script:
            self.scritti.append((self.script["testo"], self.script["grezzo"]))
            self.script = None
        else:
            for i in range(len(self.aperti) - 1, -1, -1):
                if self.aperti[i][0] == tag:
                    del self.aperti[i:]
                    break

    def handle_data(self, dati):
        if SEGNO.search(dati) or DIN.search(dati):
            for nodo in self.pila:
                nodo["aperto"] = True
        for n in SEGNO.findall(dati):
            self._segno(n)
            if self.script is None:
                self.luoghi[int(n)] = list(self.pila)
        if self.script is not None:
            self.script["testo"] += dati
            return
        for _, e in self.aperti:
            e["testo"] += dati


def ramo_di_fetch(codice, posto):
    """(indirizzo, vero se riuscita) quando quel punto dello script sta dentro .then(...) o .catch(...) di una fetch in GET; None nel dubbio."""
    chiamate = list(re.finditer(r"""\bfetch\(\s*(['"`])(/[^'"`]*)\1""", codice[:posto]))
    rami = list(re.finditer(r"\.(then|catch)\(", codice[chiamate[-1].end():posto])) if chiamate else []
    if not rami or re.search(r"\bmethod\s*:", codice[chiamate[-1].start():chiamate[-1].end() + rami[0].start()]):
        return None
    inizio = chiamate[-1].end() + rami[-1].end()
    aperte, scritto = 1, re.sub(r"'[^'\n]*'|\"[^\"\n]*\"|//[^\n]*", "", codice[inizio:posto])  # la stringa che contiene il tag resta aperta
    for c in scritto:
        aperte += {"(": 1, ")": -1}.get(c, 0)
        if not aperte:
            return None  # il ramo e' gia' finito
    # ".then(a).then(b).catch(c)": b riceve solo una risposta riuscita se a rifiuta le altre
    controllata = re.search(r"if\(!\w+\.ok\)\s*throw", codice[chiamate[-1].end():inizio])
    return (chiamate[-1][2], True) if rami[-1][1] == "then" and controllata else (chiamate[-1][2], False) if rami[-1][1] == "catch" and controllata else None


def html_in_script(codice):
    """Elementi scritti da JavaScript in una stringa: '<a href="/x/' + id + '">'."""
    if not re.search(r"<(?:a|button|form)\s", codice):
        return []
    unito = re.sub(r"""(['"`])\s*\+\s*([^'"`;]+?)\s*\+\s*\1""", lambda m: din(m[2]), codice)
    elementi = LettoreHTML(unito[re.search(r"<(?:a|button|form)\s", unito).start():]).elementi
    luoghi = [m.start() for m in re.finditer(r"<(?:a|button|form)\s", codice)]
    if len(luoghi) == len(elementi):
        for e, posto in zip(elementi, luoghi):
            e["ramo"] = ramo_di_fetch(codice, posto) if codice[posto + 1:].startswith(e["tag"]) else None
    return elementi


def pezzi(nodo):
    """Appiattisce f-string e somme in testo e nodi dinamici."""
    if isinstance(nodo, ast.Constant) and isinstance(nodo.value, str):
        genitore = getattr(nodo, "genitore", None)
        testo = nodo.value
        if isinstance(genitore, ast.Attribute) and genitore.attr == "format":
            testo = re.sub(r"\{(\w*)\}", lambda m: din(m[1] or "valore"), testo)
        elif isinstance(genitore, ast.BinOp) and isinstance(genitore.op, ast.Mod) and genitore.left is nodo:
            testo = re.sub(r"%[sd]", din("valore"), testo)
        return [testo]
    if isinstance(nodo, ast.JoinedStr):
        return [v.value for v in nodo.values]
    if isinstance(nodo, ast.BinOp) and isinstance(nodo.op, ast.Add):
        return pezzi(nodo.left) + pezzi(nodo.right)
    return [nodo]


TAG_A_META = re.compile(r"<(?:a|area|button|form)\b[^<>]*$")


def tag_a_meta(parti):
    """Il pezzo ('<a href="/x"' if prova else f'<a href="{y}"') di una somma: il tag comincia in tutti e due i rami e si chiude piu' avanti."""
    for i, p in enumerate(parti):
        rami = [pezzi(r) for r in (p.body, p.orelse)] if isinstance(p, ast.IfExp) else []
        if rami and all(TAG_A_META.search("".join(x if isinstance(x, str) else "x" for x in r)) and any(isinstance(x, str) for x in r) for r in rami):
            return i, p.test, rami
    return None


def frammenti(progetto, modulo):
    """Produce (nodo, pezzi, lettore) per ogni stringa HTML del modulo Python; lettore.scelta dice con quale esito di una prova si scrive."""

    def ricorda(nodo, parti, lettore):
        for i, pila in lettore.luoghi.items():
            progetto.segnaposti[id(parti[i])] = nodo, pila

    def visita(nodo, esterno):
        if isinstance(nodo, ast.Expr) and isinstance(nodo.value, ast.Constant):
            return
        parti = pezzi(nodo) if isinstance(nodo, (ast.Constant, ast.JoinedStr, ast.BinOp)) else [nodo]
        if parti == [nodo] or not any(isinstance(p, str) for p in parti):
            for figlio in ast.iter_child_nodes(nodo):
                yield from visita(figlio, esterno)
            return
        meta = tag_a_meta(parti)
        if meta is None:
            yield from leggi(nodo, parti, esterno, None)
            return
        i, prova, rami = meta
        for ramo, vero in zip(rami, (True, False)):
            yield from leggi(nodo, parti[:i] + ramo + parti[i + 1:], esterno, (prova, vero))

    def leggi(nodo, parti, esterno, scelta):
        testo = "".join(p if isinstance(p, str) else f"\ue000{i}\ue001" for i, p in enumerate(parti))
        contesti = {}
        if TAG_UTILE.search(testo) or (esterno and SEGNO.search(testo)):
            lettore = LettoreHTML(testo, esterno)
            lettore.scelta = scelta
            contesti = lettore.segni
            ricorda(nodo, parti, lettore)
            yield nodo, parti, lettore, testo
        elif "<" in testo and SEGNO.search(testo):  # solo contenitori: servono a sapere dove finisce il pezzo dinamico
            ricorda(nodo, parti, LettoreHTML(testo))
        for i, p in enumerate(parti):
            if not isinstance(p, str):
                yield from visita(p, contesti.get(i, esterno))

    yield from visita(modulo.albero, None)


class Righe:
    """Trova la riga sorgente di un tag cercandone il testo, in ordine."""

    def __init__(self, righe, prima, ultima):
        self.righe, self.riga, self.colonna, self.prima, self.ultima = righe, prima - 1, 0, prima, ultima

    def trova(self, grezzo):
        inizio = re.split("[\ue000\ue010\n\\\\]", grezzo or "")[0]
        for n in range(self.riga, min(self.ultima, len(self.righe))):
            c = self.righe[n].find(inizio, self.colonna if n == self.riga else 0) if inizio else -1
            if c >= 0:
                self.riga, self.colonna = n, c + len(inizio)
                return n + 1
        return self.prima


# --------------------------------------------------------------------------- rotte


def rotte_app(app, condizione=""):
    """Tutte le registrazioni nell'ordine con cui l'app le prova, OpenAPI o no."""
    from fastapi import routing

    # Da FastAPI 0.14x i router inclusi restano annidati: questa e' l'API pubblica per elencarli.
    contesti = getattr(routing, "iter_route_contexts", iter)(app.routes)
    esito = []
    for r in contesti:
        vera = getattr(r, "original_route", None) or r
        percorso = getattr(r, "path", None) or getattr(r, "path_format", None)
        if percorso is None:
            raise RuntimeError(f"Rotta senza percorso leggibile: {vera!r}. La matrice sarebbe incompleta.")
        # "percorso" e' la forma usata da OpenAPI e dai permessi; "schema" conserva i convertitori.
        base = {"percorso": re.sub(r"\{(\w+):\w+\}", r"{\1}", percorso), "schema": percorso, "condizione": condizione}
        if getattr(vera, "app", None) is not None and not getattr(vera, "endpoint", None):
            esito.append({**base, "metodo": "MOUNT", "funzione": type(vera.app).__name__, "file": "", "riga": 0,
                          "in_openapi": False, "endpoint": None})
            continue
        funzione = inspect.unwrap(getattr(vera, "endpoint", None))
        codice = getattr(funzione, "__code__", None)
        metodi = getattr(vera, "methods", None) or {"WEBSOCKET"}
        for metodo in sorted(metodi):
            if metodo == "HEAD" and "GET" in metodi:
                continue
            esito.append({**base, "metodo": metodo, "funzione": getattr(funzione, "__qualname__", str(funzione)),
                          "file": codice.co_filename if codice else "", "riga": codice.co_firstlineno if codice else 0,
                          "in_openapi": bool(getattr(vera, "include_in_schema", True)), "endpoint": funzione})
    return esito


def carica_rotte(radice: Path, progetto: Progetto):
    """Importa l'app in ambiente di prova e aggiunge i router accesi solo da opzioni."""
    for nome in ("DATABASE_URL", "QRFACILE_DB_DSN"):
        os.environ.pop(nome, None)
    os.environ.update(APP_ENV="test", APP_ROOT=str(radice))
    for nome in ("STATIC_DIR", "TEMPLATES_DIR", "UPLOADS_DIR"):
        os.environ.pop(nome, None)
    sys.path.insert(0, str(radice))
    logging.disable(logging.CRITICAL)
    warnings.simplefilter("ignore")
    app = importlib.import_module("qrfacile_app.main").app
    from fastapi import FastAPI

    rotte, avvisi = rotte_app(app), []
    note = {(r["file"], r["funzione"]) for r in rotte}
    for nome, condizione in sorted(router_condizionati(progetto).items()):
        try:
            extra = FastAPI(openapi_url=None)
            extra.include_router(importlib.import_module(nome).router)
        except Exception as errore:  # un modulo opzionale rotto va segnalato, non nascosto
            avvisi.append(f"router opzionale non importabile: {nome} ({type(errore).__name__})")
            continue
        rotte += [r for r in rotte_app(extra, condizione) if (r["file"], r["funzione"]) not in note]
    return rotte, avvisi


def router_condizionati(progetto):
    """Moduli il cui router e' importato dentro un if: {modulo: condizione}."""
    esito = {}
    for m in progetto.moduli.values():
        for nodo in m.nodi:
            if isinstance(nodo, ast.If):
                for x in nodo.body:
                    if isinstance(x, ast.ImportFrom) and any(a.name == "router" for a in x.names) and x.module in progetto.moduli:
                        esito[x.module] = f"solo se {codice_di(nodo.test)}"
    return esito


def intero(endpoint, nome):
    try:
        nota = inspect.signature(endpoint).parameters[nome].annotation
    except (KeyError, TypeError, ValueError):
        return False
    return nota is int or nota == "int"


def compila(percorso, endpoint):
    """Regex del percorso; un parametro int rifiuta il testo, come fa FastAPI con 422."""
    fuori, fine = "", 0
    for m in re.finditer(r"\{(\w+)(?::(\w+))?\}", percorso):
        tipo = "\\d+" if m[2] == "int" or intero(endpoint, m[1]) else ".*" if m[2] == "path" else "[^/]+"
        fuori += re.escape(percorso[fine:m.start()]) + tipo
        fine = m.end()
    return regola(fuori + re.escape(percorso[fine:]) + r"\Z")


def generica(percorso):
    """Rotta che raccoglie qualunque primo segmento, per esempio /{legacy_slug}."""
    return percorso.startswith("/{")


class Instradatore:
    def __init__(self, rotte):
        self.voci = [(r, compila(r["schema"], r.get("endpoint"))) for r in rotte if r["metodo"] != "MOUNT"]
        self.mount = [r["percorso"] for r in rotte if r["metodo"] == "MOUNT"]
        self._cercate = {}

    @staticmethod
    def compatibili(tratti, rotta):
        if len(tratti) != len(rotta):
            return False
        for t, r in zip(tratti, rotta):
            fisso = ".*".join(map(re.escape, re.split("\ue010[^\ue011]*\ue011", t)))
            parametro = ".+".join(map(re.escape, re.split(r"\{[^}]*\}", r)))
            if not regola(fisso).fullmatch(r) and not regola(parametro).fullmatch(DIN.sub("x", t)):
                return False
        return True

    def cerca(self, metodo, destinazione):
        """(rotta, stato, altri metodi) per un percorso con parti dinamiche marcate."""
        if (metodo, destinazione) not in self._cercate:
            self._cercate[metodo, destinazione] = self._cerca(metodo, destinazione)
        return self._cercate[metodo, destinazione]

    def _cerca(self, metodo, destinazione):
        prove = []
        n = len(DIN.findall(destinazione))
        for valori in itertools.product(("1", "x", ""), repeat=min(n, 4)):
            it = iter(valori)
            prova = DIN.sub(lambda m: next(it, "1"), destinazione)
            prova = unquote(prova.split("?")[0].split("#")[0])
            if prova and prova not in prove:
                prove.append(prova)
        altri, larga = set(), None
        for prova in prove:
            for r, regola in self.voci:
                if regola.match(prova):
                    if r["metodo"] != metodo:
                        altri.add(r["metodo"])
                    elif generica(r["percorso"]):
                        larga = larga or r
                    else:
                        return r, "trovata", altri
        if larga and DIN.match(destinazione.lstrip("/")):
            return larga, "compatibile", altri
        if n:  # la parte dinamica puo' essere un tratto fisso: /legal/{doc} e /legal/privacy
            tratti = destinazione.split("?")[0].split("#")[0].split("/")
            simili = [r for r, _ in self.voci if r["metodo"] == metodo and not generica(r["percorso"])
                      and self.compatibili(tratti, r["percorso"].split("/"))]
            if simili and any(t and not DIN.search(t) for t in tratti[1:]):
                return simili[0], "compatibile", altri
        if altri:
            return None, "metodo errato", altri
        return (larga, "solo rotta generica", altri) if larga else (None, "assente", altri)


# --------------------------------------------------------------------------- analisi


def ruoli_ordinati(insieme):
    return [r for r in RUOLI if r in insieme]


def leggi_permessi(file):
    esito = {}
    if file.is_file():
        with file.open(encoding="utf-8", newline="") as f:
            for r in csv.DictReader(f, delimiter="\t"):
                esito[r["method"], r["path"]] = ruoli_ordinati({TSV_RUOLI[c] for c in r["allowed"]})
    return esito


# Il TSV prova una risorsa sola, quasi sempre della cantina, con permessi fissi. Per queste regole il secondo controllo, dopo
# quello sul ruolo, guarda soltanto di chi e' la risorsa o quale permesso ha dato la cantina, mai il ruolo: entra ogni ruolo
# ammesso da require_any_role, con la propria risorsa o con quel permesso. Lo provano i test di test_button_matrix.py.
# Le altre regole restano com'erano: per esempio "profile" e "payout" dopo require_any_role chiedono un ruolo preciso.
REGOLE_SULLA_RISORSA = {
    "campaign": "la campagna e' di chi l'ha creata", "card": "il biglietto e' del titolare o di chi lo aggiorna", "draft": "la bozza e' di chi l'ha creata",
    "external": "il QR Link e' di chi l'ha creato", "link": "il QR Link e' di chi l'ha creato",
    "clone": "serve il permesso di creare dato dalla cantina", "create": "serve il permesso di creare dato dalla cantina", "export": "serve il permesso di scaricare dato dalla cantina",
    "search": "serve il permesso di scaricare dato dalla cantina", "select": "serve il collegamento con la cantina",
}
# Pulsanti che la pagina non mostra a certi ruoli, o che per quei ruoli portano sempre a un rifiuto. Chiave: file, indirizzo
# ("*" per tutti; con la query solo se e' lei a distinguere) e, se serve, testo o funzione. Li provano i test di test_button_matrix.py.
TOLTE_A = {
    ("qrfacile_app/guide_pages.py", "/app/wine-formats"): ("business",),
    ("qrfacile_app/retro_ui.py", "/app/wine-formats"): ("business",),
    ("qrfacile_app/export_qr_ui.py", "/app/wine/{wine_id}/export/send"): ("studio", "collaboratore"),
    ("qrfacile_app/export_qr_ui.py", "#invio-tipografia"): ("studio", "collaboratore"),
    ("qrfacile_app/gs1_ui.py", "/app/wine/{wine_id}/stampa/profilo"): ("studio", "collaboratore", "admin"),
    ("qrfacile_app/wine_hub_ui.py", "/app/wine/{wine_id}/images", "Guarda"): ("cantina", "admin"),
    ("qrfacile_app/dashboard_ui.py", "/app/dashboard", "Togli il filtro"): ("studio", "collaboratore"),
    # gli esempi pubblici usano demo=True: niente pulsanti della bozza, niente scelta, menu verso /ai-demo
    ("qrfacile_app/ai_sector.py", "*", "compose"): ("visitatore",),
    ("qrfacile_app/ai_studio.py", "/app/ai/{key}", "Scegli questa grafica →"): ("visitatore",),
    **{("qrfacile_app/ai_studio.py", f"/app/ai/{k}", "page"): ("visitatore",) for k in ("link", "marketing", "vcard", "menu", "events", "quiz", "warehouse")},  # Wine porta ai vini
    # solo i vini di chi possiede la cantina; le pagine Wine rifiutano l'account azienda
    ("qrfacile_app/ai_bindings.py", "/app/wine/{row['id']}/export"): ("studio", "collaboratore", "admin", "business"),
    ("qrfacile_app/ai_bindings.py", "/app/new-wine-master"): ("business",),
    ("qrfacile_app/ai_design.py", "/app/ai/wine", "resume_link"): ("studio", "collaboratore", "admin", "business"),
    ("qrfacile_app/ai_design.py", "/app/ai/wine"): ("business",),
    # l'area di chi e' entrato: la cantina va sempre ai suoi vini, all'admin non si chiede di verificare l'email
    # l'azienda non arriva mai ai vini. Vale in ogni file che scrive page_after_login(user) in questi due pulsanti
    **{("*", via, testo): (ruolo,) for testo in ("La tua area", "Vai alla tua area")
       for via, ruolo in (("/app/start", "cantina"), ("/app/dashboard", "business"), ("/verify-email-required", "admin"))},
    # testata predefinita: chi e' entrato ha «La tua area», il visitatore i tre pulsanti (test_g8_ruoli.py la legge in ogni pagina e per ogni ruolo)
    **{("qrfacile_app/ui_shell.py", via, "_public_actions"): ("cantina", "studio", "collaboratore", "admin", "business")
       for via in ("/login", "/register-winery", "/register-studio")},
    **{("qrfacile_app/ui_shell.py", prima + via, "La tua area"): ("visitatore", *tolti, *senza)
       for via, tolti in (("/app/start", ("cantina",)), ("/app/dashboard", ("business",)), ("/app/link", ()))
       for prima, senza in (("", ()), ("/verify-email-required?next=", ("admin",)))},
    ("qrfacile_app/invitations_ui.py", "/logout", "_company_note"): ("visitatore", "cantina", "studio", "collaboratore", "admin"),
    # chi puo' sempre modificare non trova mai i testi di chi guarda soltanto; chi non pubblica non trova i pulsanti di chi pubblica
    ("qrfacile_app/wine_flow_ui.py", "/app/wine/{wine_id}/publish", "review"): ("studio", "collaboratore"),
    ("qrfacile_app/wine_flow_ui.py", "/app/wine/{wine_id}/export", "Invialo per email"): ("studio", "collaboratore"),
    ("qrfacile_app/wine_flow_ui.py", "/app/wine/{wine_id}/compliance", "Guarda i dati"): ("cantina", "admin"),
    ("qrfacile_app/wine_hub_ui.py", "/app/wine/{wine_id}/{look_at}"): ("cantina", "admin"),
    ("qrfacile_app/wine_images_ui.py", "/app/wine/{wine_id}/images", "Immagini Guarda fronte e retro"): ("cantina", "admin"),
    ("qrfacile_app/wine_images_ui.py", "/app/wine/{wine_id}/compliance", "Dati obbligatori Guarda i dati del vino"): ("cantina", "admin"),
    # la spiegazione «Cantina non attiva»: la cantina vede solo le proprie, che sono sempre attive
    ("qrfacile_app/labels_search.py", "/app/labels/search", "_inactive_winery_page"): ("cantina",),
    # reinvio, revoca e invito li fanno solo cantina e studio: all'admin la pagina non li offre
    ("qrfacile_app/invitations_ui.py", "/app/invitations/{item['id']}/resend"): ("admin",),
    ("qrfacile_app/winery_settings_ui.py", "/app/invitations/{inv['id']}/resend"): ("admin",),
    ("qrfacile_app/winery_settings_ui.py", "/app/invitations/{inv['id']}/revoke"): ("admin",),
    ("qrfacile_app/winery_settings_ui.py", "#invite-studio", "Invita studio"): ("admin",),
    # Link non chiede mai le condizioni all'admin; Wine si attiva solo da un account azienda
    ("qrfacile_app/checkout_ui.py", "/app/link", "live_refusal"): ("visitatore", "admin"),
    ("qrfacile_app/checkout_ui.py", "/support", "scrivi all’assistenza"): ("visitatore",),
    **{("qrfacile_app/modules/link/app_ui.py", via, "_acceptance_form"): ("admin",) for via in ("/terms", "/privacy", "/app/link/accept")},
    ("qrfacile_app/modules/account.py", "/app/modules/wine/activate"): ("cantina", "studio", "collaboratore", "admin"),
    # quando un'azienda attiva Wine il suo account diventa cantina: un'azienda con i vini non esiste
    ("qrfacile_app/start_ui.py", "/app/dashboard", "Dashboard"): ("business",),
    # il titolare puo' condividere un biglietto solo con chi non e' admin
    ("qrfacile_app/business_card.py", "/app/business-cards/{r['slug']}", "Modifica bozza condivisa"): ("admin",),
    # solo l'azienda parte da QRFacile Link: gli altri dal Centro Moduli
    ("qrfacile_app/ui_shell.py", "/app/link", "Menu"): ("cantina", "studio", "collaboratore", "admin"),
    ("qrfacile_app/ui_shell.py", "/app/link", ""): ("cantina", "studio", "collaboratore", "admin"),
    # la stessa funzione scrive la pagina pubblica e quella riservata: questi indirizzi stanno solo nella seconda
    ("qrfacile_app/public.py", "/app/wine/{row['wine_id']}/preview"): ("visitatore", "business"),
    ("qrfacile_app/business_card.py", "/app/business-cards/{slug}/preview"): ("visitatore",),
    ("qrfacile_app/retro_ui.py", "/app/wine/{wine_id}/retro"): ("visitatore", "business"),
    ("qrfacile_app/gs1_ui.py", "/app/start", "_page"): ("visitatore", "business"),
    ("qrfacile_app/gs1_ui.py", "/app/dashboard", "_page"): ("visitatore", "business"),
    ("qrfacile_app/modules/private_editor.py", "/app/start", "PrivateEditor.render"): ("visitatore",),
    ("qrfacile_app/error_pages.py", "/app/billing"): ("visitatore",),
    # l'azienda che riceve un invito legge quale account serve; il link di un invito lo riceve solo chi puo' mandarlo
    ("qrfacile_app/invitations_ui.py", "/app/invite/decide"): ("business",),
    # l'invito non piu' ricordato: il Centro inviti rifiuta l'azienda, quindi la pagina non glielo propone; «Riapri l'invito» compare
    # solo dopo una risposta inviata, e /app/invite/decide respinge prima il visitatore e l'azienda (test_g11_voci.py)
    ("qrfacile_app/invitations_ui.py", "/app/invitations", "_not_remembered_page"): ("business",),
    ("qrfacile_app/invitations_ui.py", "{invite.link}", "_not_remembered_page"): ("visitatore", "business"),
    ("qrfacile_app/invitations_ui.py", "", "link_page"): ("admin",),
    ("qrfacile_app/invitations_ui.py", "{back[0]}", "link_page"): ("admin",),
    # QR Link 10 non e' fra i pacchetti di /pricing e in vendita reale l'admin legge un avviso al suo posto
    **{("qrfacile_app/checkout_ui.py", via, testo): ("visitatore", "admin") for via, testo in (
        ("/terms", "condizioni"), ("/privacy", "l’informativa privacy"), ("/app/link", "apri Link e verifica le condizioni del modulo"),
        ("/paypal/start", "Ordine con obbligo di pagare · {amount_cents / 100}€"))},
    ("qrfacile_app/checkout_ui.py", "/login", "paypal_checkout_form"): ("cantina", "studio", "collaboratore", "admin", "business"),
    ("qrfacile_app/checkout_ui.py", "/paypal/start", "Acquista ora"): ("visitatore",),
    ("qrfacile_app/billing_ui.py", "/support", "Chiedi all’assistenza"): ("business",),
    # l'indirizzo con la cantina gia' scelta: la cantina ha quello semplice
    ("qrfacile_app/premium_ui.py", "/app/new-wine?winery_id={scope[0]}", "Crea un lotto"): ("cantina",),
    ("qrfacile_app/checkout_ui.py", "/paypal/start", "Vecchio pacchetto non acquistabile online"): ("visitatore", "cantina", "admin", "business"),
}


def tolte_qui(progetto):
    """TOLTE_A, piu' le righe legate a una funzione che questa app ha."""
    ci_sono = {(f.modulo.file, f.nome) for f in progetto.funzioni}
    return {**TOLTE_A, **{k: ruoli for k, (ruoli, file, nome) in TOLTE_SOLO_CON.items() if (file, nome) in ci_sono}}


def chiavi_di_tolte_a(file, destinazione, testo, funzione):
    """Le righe di TOLTE_A che riguardano una voce, dalla piu' precisa."""
    scritta = mostra(destinazione or "")
    via = scritta.split("?")[0]
    return ((file, scritta, testo), (file, via, testo), (file, via, funzione), (file, via), (file, "*", funzione), ("*", via, testo))


# Righe di TOLTE_A che valgono solo se l'app ha questa funzione: senza, la pagina mostra ancora quel pulsante.
TOLTE_SOLO_CON = {
    # le condizioni stanno nel modulo dei pacchetti vino: nei prezzi e nei crediti lo trova solo chi li puo' comprare (test_g8_vetrine.py)
    **{("qrfacile_app/checkout_ui.py", via, testo): (("studio", "collaboratore", "admin", "business"), "qrfacile_app/pricing_ui.py", "_instead_of_buying")
       for via, testo in (("/terms", "condizioni di acquisto"), ("/support", "richiedi preventivo"))},
    # nei prezzi chi e' entrato e non e' una cantina trova l'assistenza al posto di «Acquista»
    ("qrfacile_app/checkout_ui.py", "/paypal/start", "Acquista"): (("studio", "collaboratore", "admin", "business"), "qrfacile_app/pricing_ui.py", "_instead_of_buying"),
    ("qrfacile_app/pricing_ui.py", "/support", "Chiedi all’assistenza"): (("studio", "collaboratore", "admin"), "qrfacile_app/pricing_ui.py", "_instead_of_buying"),
    ("qrfacile_app/pricing_ui.py", "/support", "Chiedi un preventivo all’assistenza"): (("visitatore", "cantina", "business"), "qrfacile_app/pricing_ui.py", "_instead_of_buying"),
}
AREE_PRIVATE = ("/app", "/admin", "/api", "/studio", "/internal", "/paypal")


def leggi_regole(file):
    """{(metodo, percorso): regola del TSV}."""
    if not file.is_file():
        return {}
    with file.open(encoding="utf-8", newline="") as f:
        return {(r["method"], r["path"]): r["policy"] for r in csv.DictReader(f, delimiter="\t")}


def accesso_facoltativo(progetto, funzione):
    """Vero se la funzione dice chi e' entrato, oppure None: try: return get_current_user(...) except ...: return None.

    Vale anche se risponde a una domanda su chi e' entrato, e no per il visitatore: except ...: return False.
    """
    if risposta_del_visitatore(funzione) is not None:
        return True
    letture = [x for x in funzione.nodi if isinstance(x, ast.Name) and x.id == "get_current_user"]
    if not letture:
        return False
    for x in letture:
        catena = progetto.ambito(x)[2]
        prova = next((y for y in catena if isinstance(y, ast.Try)), None)
        if prova is None or not any(y in catena for y in prova.body) or not any(
                isinstance(y, ast.Return) and isinstance(y.value, ast.Constant) and (y.value.value is None or y.value.value is False)
                for h in prova.handlers for y in ast.walk(h)):
            return False
    return True


def solo_una_scelta(nodo):
    """Vero se la risposta decide soltanto un pezzo di pagina: "a if f() else b", oppure un "if" che non chiude la funzione."""
    sopra = nodo.genitore
    while isinstance(sopra, (ast.BoolOp, ast.UnaryOp)):
        nodo, sopra = sopra, sopra.genitore
    if isinstance(sopra, ast.IfExp):
        return sopra.test is nodo
    return isinstance(sopra, ast.If) and sopra.test is nodo and not any(isinstance(x, (ast.Return, ast.Raise)) for x in ast.walk(sopra))


def dice_chi_e_entrato(progetto, nodo):
    """Vero se l'espressione e' l'utente entrato, oppure None per il visitatore."""
    if isinstance(nodo, ast.Name):
        f = progetto.ambito(nodo)[1]
        valori = f.assegnati.get(nodo.id, []) if f and nodo.id not in f.parametri else []
        return bool(valori) and all(isinstance(v, ast.Call) and dice_chi_e_entrato(progetto, v) for v in valori)
    f = progetto.funzione(nodo.func) if isinstance(nodo, ast.Call) else None
    return f is not None and accesso_facoltativo(progetto, f) and not any(
        isinstance(x, ast.Return) and isinstance(x.value, ast.Constant) and type(x.value.value) is bool for x in f.nodi)


def risposta_del_visitatore(f):
    """True o False se la funzione e' una domanda come nessuno_e_entrato(request) che da' quella risposta al visitatore e sempre l'altra a chi e' entrato; None se no."""
    corpo = [x for x in f.nodo.body if not isinstance(x, ast.Expr)] if f else []
    if len(corpo) != 2 or not isinstance(corpo[0], ast.Try) or not isinstance(corpo[1], ast.Return) or corpo[0].orelse or corpo[0].finalbody:
        return None
    if len(corpo[0].body) != 1 or codice_di(corpo[0].body[0]) != "get_current_user(request)":
        return None
    negato = [h.body[0].value for h in corpo[0].handlers if codice_di(h.type or h) == "HTTPException" and len(h.body) == 1 and isinstance(h.body[0], ast.Return)]
    valori = [x.value if isinstance(x, ast.Constant) else None for x in (*negato, corpo[1].value)]
    return valori[0] if len(valori) == 2 and all(type(x) is bool for x in valori) and valori[0] != valori[1] else None


def implica(progetto, prova, vero):
    """"dentro" o "fuori" se, con questo esito della prova, chi guarda e' di sicuro entrato o di sicuro un visitatore; "" nel dubbio."""
    if isinstance(prova, ast.UnaryOp) and isinstance(prova.op, ast.Not):
        return implica(progetto, prova.operand, not vero)
    if isinstance(prova, ast.BoolOp):
        return next(filter(None, (implica(progetto, x, vero) for x in prova.values)), "") if isinstance(prova.op, ast.And) is vero else ""
    if isinstance(prova, ast.Compare) and len(prova.ops) == 1 and isinstance(prova.ops[0], (ast.Is, ast.IsNot)):
        nullo = isinstance(prova.comparators[0], ast.Constant) and prova.comparators[0].value is None
        if not nullo or not dice_chi_e_entrato(progetto, prova.left):
            return ""
        return "fuori" if isinstance(prova.ops[0], ast.Is) is vero else "dentro"
    if dice_chi_e_entrato(progetto, prova):
        return "dentro" if vero else "fuori"
    risposta = risposta_del_visitatore(progetto.funzione(prova.func)) if isinstance(prova, ast.Call) else None
    return "" if risposta is None else "fuori" if risposta is vero else "dentro"


def chi_vede(progetto, nodo):
    """"dentro", "fuori" o "": se il codice arriva qui solo per chi e' entrato, o solo per il visitatore."""
    _, funzione, catena = progetto.ambito(nodo)
    precedente = nodo
    for x in catena if funzione else ():
        lato = ""
        if isinstance(x, ast.IfExp) and precedente is not x.test:
            lato = implica(progetto, x.test, precedente is x.body)
        for nome in ("body", "orelse", "finalbody"):
            blocco = getattr(x, nome, None)
            if not isinstance(blocco, list) or not any(precedente is y for y in blocco):
                continue
            if isinstance(x, ast.If):
                lato = lato or implica(progetto, x.test, nome == "body")
            for y in itertools.takewhile(lambda z: z is not precedente, blocco):  # "if ...: return" scritto prima
                if isinstance(y, ast.If) and not y.orelse and isinstance(y.body[-1], (ast.Return, ast.Raise)):
                    lato = lato or implica(progetto, y.test, False)
        if lato or x is funzione.nodo:
            return lato
        precedente = x
    return ""


def sostituiti(progetto):
    """[(costante, funzione, elemento)]: pulsanti che la pagina di chi e' entrato perde, con html.replace(COSTANTE, altro)."""
    esito = []
    for m in progetto.moduli.values():
        for x in m.nodi:
            if not (isinstance(x, ast.Call) and isinstance(x.func, ast.Attribute) and x.func.attr == "replace" and len(x.args) == 2 and isinstance(x.args[0], ast.Name)):
                continue
            nome, funzione = x.args[0].id, progetto.ambito(x)[1]
            valori = m.assegnati.get(nome, [])
            if funzione is None or nome in funzione.assegnati or nome in funzione.parametri or len(valori) != 1 or not isinstance(valori[0], ast.Constant) or not isinstance(valori[0].value, str):
                continue
            elementi = LettoreHTML(valori[0].value).elementi
            if len(elementi) == 1 and elementi[0]["tipo"] == "link" and chi_vede(progetto, x) == "dentro":
                esito.append(((m.nome, nome), funzione, elementi[0]))
    return esito


def mai_cercato_da_dentro(progetto, nodo, gestore):
    """Vero se chi e' entrato non trova questo pulsante in quella pagina: la funzione che lo scrive esce prima con "if parametro: return ...",
    e il gestore passa in quel parametro "valore if utente else ''"."""
    _, funzione, catena = progetto.ambito(nodo)
    if funzione is None:
        return False
    corpo = list(itertools.takewhile(lambda y: y not in catena and y is not nodo, funzione.nodo.body))
    nomi = [y.test.id for y in corpo if isinstance(y, ast.If) and not y.orelse and isinstance(y.test, ast.Name) and isinstance(y.body[-1], ast.Return)
            and y.test.id in funzione.parametri and y.test.id not in funzione.assegnati]

    def pieno(f, nome, visti=()):
        """Da quel gestore si arriva a f, e sempre con quel parametro pieno per chi e' entrato."""
        raggiunte = {gestore, *progetto.raggiunte(gestore)}
        chiamate = [c for c in progetto.chiamate.get(f, []) if progetto.ambito(c)[1] in raggiunte]
        if (f, nome) in visti or not chiamate or any(not isinstance(c.genitore, ast.Call) or c.genitore.func is not c for c in progetto.citazioni[f]):
            return False
        for c in chiamate:
            chi, valore = progetto.ambito(c)[1], progetto.argomento(c, f, nome)
            if isinstance(valore, ast.Name) and valore.id in chi.parametri and valore.id not in chi.assegnati:
                if not pieno(chi, valore.id, (*visti, (f, nome))):
                    return False
            elif not (isinstance(valore, ast.IfExp) and isinstance(valore.orelse, ast.Constant) and not valore.orelse.value and chi_vede(progetto, valore.body) == "dentro"):
                return False
        return True

    return any(pieno(funzione, n) for n in nomi)


def parametro_pieno(progetto, nodo):
    """(funzione, parametro) se il pezzo di HTML vale solo quando quel parametro e' pieno: "if area: return ..."."""
    _, funzione, catena = progetto.ambito(nodo)
    precedente = nodo
    for x in catena if funzione else ():
        if x is funzione.nodo:
            return None
        if isinstance(x, ast.If) and any(precedente is y for y in x.body) and isinstance(x.test, ast.Name) and x.test.id in funzione.parametri and x.test.id not in funzione.assegnati:
            return funzione, x.test.id
        precedente = x
    return None


def pieno_solo_da_dentro(progetto, funzione, nome, visti=()):
    """Vero se ogni chiamata lascia vuoto quel parametro, o lo riempie soltanto per chi e' entrato."""
    chiamate = progetto.chiamate.get(funzione, [])
    if (funzione, nome) in visti or not chiamate or any(not isinstance(c.genitore, ast.Call) or c.genitore.func is not c for c in progetto.citazioni[funzione]):
        return False
    for c in chiamate:
        chi, valore = progetto.ambito(c)[1], progetto.argomento(c, funzione, nome)
        if isinstance(valore, ast.Constant) and not valore.value:
            continue
        if chi and isinstance(valore, ast.Name) and valore.id in chi.parametri and valore.id not in chi.assegnati:
            if not pieno_solo_da_dentro(progetto, chi, valore.id, (*visti, (funzione, nome))):
                return False
        elif isinstance(valore, ast.IfExp) and isinstance(valore.orelse, ast.Constant) and not valore.orelse.value and chi_vede(progetto, valore.body) == "dentro":
            continue
        elif valore is None or not any(isinstance(y, ast.Call) and getattr(y.func, "id", "") == "get_current_user" for y in ast.walk(valore)):  # al visitatore risponde con un rimando
            return False
    return True


def togli_pagine_senza_il_cercato(progetto, elementi, gestori):
    """html.replace(COSTANTE, altro) non trova nulla nelle pagine che a chi e' entrato non scrivono quel pulsante: li' "altro" non si vede.

    Se nella pagina non si riconosce nessun pulsante uguale a quello cercato, la pagina resta: potrebbe scriverlo codice che non si legge.
    """
    in_uso = [e for e in elementi if e["in_uso"] == "si" and e["tipo"] == "link"]
    for m in progetto.moduli.values():
        for x in m.nodi:
            if not (isinstance(x, ast.Call) and isinstance(x.func, ast.Attribute) and x.func.attr == "replace" and len(x.args) == 2 and isinstance(x.args[0], ast.Name)):
                continue
            funzione, valori = progetto.ambito(x)[1], m.assegnati.get(x.args[0].id, [])
            if funzione is None or len(valori) != 1 or not isinstance(valori[0], ast.Constant) or not isinstance(valori[0].value, str) or chi_vede(progetto, x) != "dentro":
                continue
            letti = LettoreHTML(valori[0].value).elementi
            if len(letti) != 1 or letti[0]["tipo"] != "link":
                continue
            testo, via, scritti = letti[0]["testo"].strip(), letti[0]["attributi"].get("href"), {id(y) for y in ast.walk(x.args[1])}
            cercati = [e for e in in_uso if (e["_testo"].strip(), e["_destinazione"]) == (testo, via)]
            for e in in_uso:
                if id(e["_nodo"]) not in scritti:
                    continue
                vuote = set()
                for p in e["_pagine"]:
                    qui, chi = [c for c in cercati if p in c["_pagine"]], [g for g, percorsi in gestori.items() if p in percorsi]
                    if qui and chi and all(c["_nodo"] is not None and mai_cercato_da_dentro(progetto, c["_nodo"], g) for c in qui for g in chi):
                        vuote.add(p)
                if vuote:
                    e["_pagine"] = [p for p in e["_pagine"] if p not in vuote]
                    e["pagine"], e["numero_pagine"] = e["_pagine"][:12], len(e["_pagine"])
                    if not e["_pagine"]:
                        e["in_uso"], e["prova_non_uso"] = "no: sostituisce un testo che nessuna pagina scrive a chi e' entrato", f"{e['file']}:{e['riga']}"


def togli_pagine_dei_soli_entrati(elementi, pagine):
    """Un pulsante per il solo visitatore non sta nelle pagine che lasciano vuoto quel parametro soltanto a chi e' entrato.

    I Prezzi passano actions_html="" if user else "<a ...>": i pulsanti predefiniti della testata li' si scrivono solo per chi e' entrato,
    che trova «La tua area». Il visitatore vede quelli della pagina, anche se testo, indirizzo e posto sono gli stessi.
    "pagine" sono quelle da cui il visitatore arriva a ogni funzione: pagine_per_funzione(..., visitatore=True).
    """
    for e in elementi:
        if e["in_uso"] != "si" or e["ruoli"] != ["visitatore"] or e["_funzione"] is None or e["_possibili"]:
            continue
        restano = [p for p in e["_pagine"] if p in pagine.get(e["_funzione"], ())]
        if restano:  # senza pagine la voce potrebbe stare ovunque: nel dubbio non si tocca
            e["_pagine"], e["pagine"], e["numero_pagine"] = restano, restano[:12], len(restano)


def risposta_di_errore(progetto, nodo):
    """True se il pezzo di HTML e' scritto dentro HTMLResponse(..., status_code=404), False se quella risposta e' sempre 200, None se non si legge."""
    _, funzione, catena = progetto.ambito(nodo) if nodo is not None else (None, None, ())
    risposte = [x for x in catena if isinstance(x, ast.Call) and getattr(x.func, "id", "") == "HTMLResponse"]
    if funzione is None or len(risposte) != 1 or len(risposte[0].args) > 1 or any(k.arg is None for k in risposte[0].keywords) \
            or any(isinstance(x, ast.Attribute) and x.attr == "status_code" and isinstance(x.ctx, ast.Store) for x in funzione.nodi):
        return None
    stato = next((k.value for k in risposte[0].keywords if k.arg == "status_code"), None)
    if stato is None:
        return False
    return stato.value >= 400 if isinstance(stato, ast.Constant) and type(stato.value) is int else None


def testo_cercato(nodo):
    """Vero per il testo scritto dentro html.replace("...", altro): serve a trovarlo, non a mostrarlo."""
    chiamata = getattr(nodo, "genitore", None)
    return isinstance(chiamata, ast.Call) and isinstance(chiamata.func, ast.Attribute) and chiamata.func.attr == "replace" and len(chiamata.args) == 2 and chiamata.args[0] is nodo


def solo_cercata(progetto, costante):
    """Vero se la costante serve solo a trovare un testo da sostituire: nessuna pagina la scrive."""
    m = progetto.moduli[costante[0]]
    usi = [x for x in m.nodi if isinstance(x, ast.Name) and x.id == costante[1] and isinstance(x.ctx, ast.Load)]
    altrove = any(tuple(da) == tuple(costante) for altro in progetto.moduli.values() for da in altro.importati.values())  # anche con un altro nome
    return bool(usi) and not altrove and all(isinstance(x.genitore, ast.Call) and getattr(x.genitore.func, "attr", "") == "replace" and x.genitore.args[0] is x for x in usi)


def calcola_soltanto(progetto, chiamata):
    """Vero se la funzione che riceve l'utente ricava solo un valore, come l'indirizzo della sua area: non respinge, non rimanda, non decide la pagina."""
    f, sopra, sotto = progetto.funzione(chiamata.func), chiamata, None
    if f is None:
        return False
    while not isinstance(sopra, ast.stmt):
        sotto, sopra = sopra, sopra.genitore
    if isinstance(sopra, ast.Return) and sotto is chiamata or isinstance(sopra, (ast.If, ast.While)):
        return False
    for g in progetto.raggiunte(f):
        nomi = [x.id if isinstance(x, ast.Name) else x.attr for x in g.nodi if isinstance(x, (ast.Name, ast.Attribute))]
        if any(n in ("RedirectResponse", "HTTPException") or AUTENTICAZIONE.search(n) for n in nomi):
            return False
    return True


def ruolo_sceglie_solo_un_pezzo(f):
    """Vero se il ruolo serve solo a scegliere un testo: mai in un "if" che chiude la funzione, mai in un return."""
    derivati = set()
    for x in f.nodi:
        if not (isinstance(x, ast.Constant) and x.value == "role"):
            continue
        sopra = x
        while not isinstance(sopra, ast.stmt):
            sopra = sopra.genitore
        if not (isinstance(sopra, ast.Assign) and all(isinstance(t, ast.Name) for t in sopra.targets)):
            return False
        derivati |= {t.id for t in sopra.targets}
    for x in f.nodi:
        chiude = isinstance(x, ast.If) and any(isinstance(y, (ast.Return, ast.Raise)) for y in ast.walk(x))
        prove = [x.test] if chiude else [y.test for y in ast.walk(x) if isinstance(y, ast.IfExp)] if isinstance(x, ast.Return) else []
        if any(isinstance(y, ast.Name) and y.id in derivati for p in prove for y in ast.walk(p)):
            return False
    return True


def due_pagine(progetto, chiamata):
    """Vero per "if nessuno_e_entrato(request): return HTMLResponse(...)": anche il visitatore ha la sua pagina, non un rifiuto."""
    sopra = chiamata.genitore
    return (isinstance(sopra, ast.If) and sopra.test is chiamata and risposta_del_visitatore(progetto.funzione(chiamata.func)) is not None and len(sopra.body) == 1
            and isinstance(sopra.body[0], ast.Return) and isinstance(sopra.body[0].value, ast.Call) and getattr(sopra.body[0].value.func, "id", "") == "HTMLResponse"
            and not any(k.arg == "status_code" for k in sopra.body[0].value.keywords))


def altro_cookie(progetto, nodo):
    """Vero per la costante di un cookie scritta nello stesso modulo, con un nome diverso da quello della sessione."""
    if not isinstance(nodo, ast.Name) or not nodo.id.endswith("COOKIE"):
        return False
    sessione = {v.value for m in progetto.moduli.values() if m.nome.endswith("auth_core") for v in m.assegnati.get("COOKIE", []) if isinstance(v, ast.Constant)}
    valori = progetto.ambito(nodo)[0].assegnati.get(nodo.id, [])
    return bool(sessione and valori) and all(isinstance(v, ast.Constant) and v.value not in sessione for v in valori)


def sceglie_il_testo_dal_cookie(progetto, f, raggiunte):
    """Vero per "return not request.cookies.get(COOKIE)", se chi la chiama la usa solo per scegliere tra due testi: if ...: return f"...".

    Non apre la sessione e non respinge nessuno, e nemmeno chi la chiama lo fa nel resto della funzione. Ogni altra forma o ogni altro uso lascia il dubbio.
    """
    corpo = [x for x in f.nodo.body if not (isinstance(x, ast.Expr) and isinstance(x.value, ast.Constant))]
    if len(corpo) != 1 or not isinstance(corpo[0], ast.Return) or ast.unparse(corpo[0]) != "return not request.cookies.get(COOKIE)":
        return False
    usi = [x for g in raggiunte for x in g.nodi if isinstance(x, (ast.Name, ast.Attribute)) and progetto.funzione(x) is f]
    for x in usi:
        chiamata = x.genitore
        sopra = getattr(chiamata, "genitore", None)
        if not (isinstance(chiamata, ast.Call) and chiamata.func is x and isinstance(sopra, ast.If) and sopra.test is chiamata and not sopra.orelse and len(sopra.body) == 1
                and isinstance(sopra.body[0], ast.Return) and isinstance(sopra.body[0].value, ast.JoinedStr)):
            return False
        casa = progetto.ambito(x)[1]
        if any(isinstance(y, ast.Raise) or (getattr(y, "id", "") or getattr(y, "attr", "")) in ("RedirectResponse", "HTTPException") for y in casa.nodi):
            return False
    return bool(usi)


def mostra_a_tutti(progetto, funzione):
    """Vero se la pagina guarda chi e' entrato solo per scegliere cosa mostrare, senza respingere nessuno.

    Ogni altro controllo raggiungibile, un rifiuto, un rinvio, uno sguardo al ruolo o l'utente passato ad altre
    funzioni lasciano il dubbio.
    """
    # Il token CSRF si crea anche per chi non e' entrato: non e' un controllo di accesso.
    raggiunte = [f for f in progetto.raggiunte(funzione) if not f.modulo.nome.endswith(("auth_core", "csrf_core"))]
    facoltative = {f for f in raggiunte if accesso_facoltativo(progetto, f)}
    if not facoltative:
        return False
    for f in raggiunte:
        if f in facoltative or sceglie_il_testo_dal_cookie(progetto, f, raggiunte):
            continue
        nomi = [x for x in f.nodi if isinstance(x, (ast.Name, ast.Attribute)) and not altro_cookie(progetto, x)]
        usi = [x for x in nomi if progetto.funzione(x) in facoltative]
        if any(AUTENTICAZIONE.search(x.id if isinstance(x, ast.Name) else x.attr) for x in nomi if x not in usi):
            return False
        if not usi:
            continue
        if any(isinstance(x, ast.Raise) for x in f.nodi) or not ruolo_sceglie_solo_un_pezzo(f) \
                or any((x.id if isinstance(x, ast.Name) else x.attr) in ("RedirectResponse", "HTTPException") for x in nomi):
            return False
        chiamate = [x.genitore for x in usi]
        # Chi risponde si' o no nasconde quale controllo ha fatto: deve servire solo a scegliere cosa mostrare.
        domande = [x.genitore for x in usi if any(isinstance(y, ast.Return) and isinstance(y.value, ast.Constant) and y.value.value is False for y in progetto.funzione(x).nodi)]
        if not all(solo_una_scelta(x) or due_pagine(progetto, x) for x in domande):
            return False
        utenti = {t.id for c in chiamate if isinstance(getattr(c, "genitore", None), ast.Assign) for t in c.genitore.targets if isinstance(t, ast.Name)}
        for x in f.nodi:
            if isinstance(x, ast.Call) and any(a in chiamate or isinstance(a, ast.Name) and a.id in utenti
                                               for a in [*x.args, *(k.value for k in x.keywords)]) and not calcola_soltanto(progetto, x):
                return False
    return True


def ruoli_dal_codice(progetto, funzione, percorso="", a_fondo=False):
    """(ruoli, fonte): solo se nel gestore c'e' un'unica regola leggibile.

    Fuori dalle aree private una regola trovata in una funzione secondaria puo' valere
    solo in certi casi; dentro, non trovarne non dimostra che la rotta sia pubblica.
    """
    if funzione is None:
        return None, "gestore non trovato nel codice"
    privata = percorso.startswith(AREE_PRIVATE)
    insiemi, controlli, diretta = set(), False, False
    for f in progetto.con_gli_oggetti(funzione) if a_fondo and funzione else progetto.raggiunte(funzione, 2):
        if f.modulo.nome.endswith("auth_core"):
            continue
        for x in f.nodi:
            nome = x.id if isinstance(x, ast.Name) else x.attr if isinstance(x, ast.Attribute) else ""
            controlli = controlli or bool(nome and AUTENTICAZIONE.search(nome))
            if isinstance(x, ast.Call) and (getattr(x.func, "id", "") or getattr(x.func, "attr", "")) == "require_any_role":
                diretta = diretta or f is funzione
                nodo = x.args[1] if len(x.args) > 1 else next((k.value for k in x.keywords if k.arg == "roles"), None)
                testi = [v.value if isinstance(v, ast.Constant) else None for v in progetto.voci_possibili(nodo) or [None]]
                insiemi.add(frozenset(testi) if all(t in CODICE_RUOLI for t in testi) else None)
    if insiemi and not (diretta or privata):
        return None, "regola di ruolo solo in una funzione secondaria"
    if len(insiemi) == 1 and None not in insiemi:
        return ruoli_ordinati({r for t in insiemi.pop() for r in CODICE_RUOLI[t]}), "require_any_role nel codice"
    if insiemi:
        return None, "piu' regole o regola dinamica nel codice"
    if (controlli or privata) and mostra_a_tutti(progetto, funzione):
        return list(RUOLI), "accesso facoltativo: la pagina risponde anche a chi non e' entrato"
    if controlli or privata:
        return None, "controllo di accesso non riconducibile a un ruolo"
    return list(RUOLI), "nessun controllo di accesso nel gestore"


def controllo_csrf(progetto, funzione):
    if funzione is None:
        return "non determinabile"
    nomi = set()
    for f in progetto.raggiunte(funzione, 3):
        for x in f.nodi:
            if isinstance(x, ast.Call):
                nomi.add(getattr(x.func, "id", "") or getattr(x.func, "attr", ""))
    if "require_csrf_or_same_origin" in nomi:
        return "token o stessa origine"
    if "require_csrf" in nomi:
        return "token obbligatorio"
    simili = sorted(n for n in nomi if re.search(r"csrf|same_origin|signature|internal_token", n))
    return "altro controllo: " + ", ".join(simili) if simili else "nessun controllo trovato"


def scritture(progetto, funzione):
    """Scritture su dati raggiungibili dal gestore, con la catena di funzioni."""
    esito = []
    for f, catena in progetto.raggiunte(funzione).items():
        if f not in progetto._operazioni:
            progetto._operazioni[f] = operazioni_di(progetto, f)
        esito += [{**x, "catena": [g.nome for g in catena]} for x in progetto._operazioni[f]]
    return esito


def operazioni_di(progetto, f):
    """Le scritture nel corpo di una funzione, senza quelle delle funzioni definite al suo interno."""
    esito = []
    for x in f.nodi:
        _, interna, _ = progetto.ambito(x) if isinstance(x, (ast.Constant, ast.JoinedStr, ast.Call, ast.Name)) else (0, f, 0)
        if interna is not f:
            continue
        if isinstance(x, (ast.Constant, ast.JoinedStr)) and not isinstance(getattr(x, "genitore", None), (ast.JoinedStr, ast.Expr)):
            testo = "".join(p if isinstance(p, str) else "?" for p in pezzi(x))
            cosa = [f"{' '.join(m[1].upper().split())} {m[2]}" for m in SQL_SCRITTURA.finditer(testo)]
        elif isinstance(x, ast.Call) and isinstance(x.func, ast.Attribute) and x.func.attr in FILE_SCRITTURA:
            cosa = [f"file: {x.func.attr}"]
        elif isinstance(x, ast.Name) and isinstance(x.ctx, ast.Load):  # SQL tenuto in una costante del modulo
            testi = [codice_di(v) for v in progetto._valori(x) or [] if v is not None and progetto.ambito(v)[1] is None]
            cosa = [f"{' '.join(m[1].upper().split())} {m[2]}" for t in testi for m in SQL_SCRITTURA.finditer(t)]
        else:
            cosa = []
        esito += [{"operazione": c, "dove": f"{f.modulo.file}:{x.lineno}"} for c in cosa]
    return esito


def usi_costanti(progetto):
    """{(modulo, costante): punti delle funzioni in cui si usa}, per l'HTML scritto fuori dalle funzioni."""
    esito = defaultdict(set)
    for m in progetto.moduli.values():
        for x in m.nodi:
            if not isinstance(x, ast.Name) or not isinstance(x.ctx, ast.Load):
                continue
            funzione, nome, modulo = progetto.ambito(x)[1], x.id, m
            f = funzione
            while f and nome not in f.assegnati and nome not in f.parametri:
                f = f.padre
            if funzione is None or f:
                continue
            while modulo and nome not in modulo.assegnati:
                base, nome = modulo.importati.get(nome, (None, None))
                modulo = progetto.moduli.get(base) if nome else None
            if modulo:
                esito[modulo.nome, nome].add(x)
    return esito


def costante_di(modulo, nodo):
    """Nome della costante di modulo a cui appartiene un frammento."""
    while hasattr(nodo, "genitore"):
        padre = nodo.genitore
        if isinstance(padre, ast.Module) and isinstance(nodo, ast.Assign) and isinstance(nodo.targets[0], ast.Name):
            return modulo.nome, nodo.targets[0].id
        nodo = padre
    return None


def pagine_per_funzione(progetto, gestori, visitatore=False):
    """{funzione: percorsi GET/POST che la raggiungono}; con "visitatore", solo quelli da cui ci arriva chi non e' entrato."""
    esito, mai = defaultdict(set), senza_il_guscio(progetto, gestori, progetto.raggiunte, visitatore)
    for f, percorsi in gestori.items():
        for g in progetto.raggiunte(f):
            if (f, g) not in mai:
                esito[g] |= percorsi
    return esito


def raggiungibili(progetto, gestori):
    """Funzioni che una rotta montata, l'app o il codice eseguito all'importazione possono usare.

    Nel dubbio una funzione e' viva: un metodo lo e' se qualcuno di vivo nomina un metodo con quel nome, se la
    classe ne estende una esterna (la chiama la libreria) o se il nome e' speciale o troppo comune.
    """
    def dell_app(f):  # @app.exception_handler, @app.middleware
        radici = [d.func.value if isinstance(d, ast.Call) and isinstance(d.func, ast.Attribute) else None for d in f.nodo.decorator_list]
        return any(isinstance(r, ast.Name) and r.id == "app" for r in radici)

    def della_libreria(f):
        nome, classe = f.nome.rsplit(".", 1)[-1], f.modulo.classi.get(f.classe)
        return nome.startswith("__") or nome in METODI_COMUNI or classe is None or bool(classe.bases or classe.keywords)

    vive = set(gestori) | {f for f in progetto.funzioni if dell_app(f) or f.classe and della_libreria(f)}
    for m in progetto.moduli.values():
        for nodo in m.nodi:
            if isinstance(nodo, (ast.Name, ast.Attribute)) and isinstance(nodo.ctx, ast.Load) and progetto.ambito(nodo)[1] is None:
                f = progetto.funzione(nodo)
                vive |= {f} if f else set(progetto.metodi.get(nodo.attr, ())) if isinstance(nodo, ast.Attribute) else set()
    coda = list(vive)
    while coda:
        nuove = progetto.larghe(coda.pop()) - vive
        vive |= nuove
        coda += nuove
    return vive


def perche_non_in_uso(progetto, funzione):
    """La prova che la funzione non e' raggiunta: chi la nomina."""
    nome = funzione.nome.rsplit(".", 1)[-1]
    usi = progetto.attributi[nome] if funzione.classe else progetto.citazioni[funzione]
    chi = sorted({f"{m.file}:{n.lineno} {f.nome if f else ''}".strip() for n in usi for m, f, _ in [progetto.ambito(n)] if f is not funzione})
    return "la nominano solo funzioni non raggiunte: " + ", ".join(chi[:5]) if chi else "nessun punto del codice la nomina"


def dopo_un_ritorno(progetto, nodo):
    """Riga del return o raise che, nello stesso blocco, viene sempre eseguito prima di questo codice; 0 se non c'e'."""
    precedente = nodo
    for x in progetto.ambito(nodo)[2]:
        for blocco in (getattr(x, c, None) for c in ("body", "orelse", "finalbody")):
            if isinstance(blocco, list) and any(precedente is y for y in blocco):
                prima = itertools.takewhile(lambda y: y is not precedente, blocco)
                riga = next((y.lineno for y in prima if isinstance(y, (ast.Return, ast.Raise))), 0)
                if riga:
                    return riga
        precedente = x
    return 0


def pagine_per_interfaccia(progetto, gestori):
    """{funzione: pagine da cui puo' essere usata} contando anche i metodi e le funzioni ricevute che il codice non dice con certezza."""
    esito, mai = defaultdict(set), senza_il_guscio(progetto, gestori, progetto.raggiunte_larghe)
    for f, percorsi in gestori.items():
        for g in progetto.raggiunte_larghe(f):
            if (f, g) not in mai:
                esito[g] |= percorsi
    return esito


def parametro_vuoto(progetto, nodo):
    """(funzione, parametro) se il pezzo di HTML vale solo quando quel parametro e' vuoto: "if not azioni: azioni = ..."."""
    _, funzione, catena = progetto.ambito(nodo)
    precedente = nodo
    for x in catena:
        if funzione is None or x is funzione.nodo:
            return None
        if isinstance(x, ast.If) and any(precedente is y for y in x.body) and isinstance(x.test, ast.UnaryOp) and isinstance(x.test.op, ast.Not):
            if isinstance(x.test.operand, ast.Name) and x.test.operand.id in funzione.parametri:
                return funzione, x.test.operand.id
        precedente = x
    return None


def pagine_dalle_chiamate(progetto, funzione, pagine):
    """Le pagine da cui si arriva davvero alla funzione, se tutte le sue chiamate stanno in un ramo leggibile di "if parametro is None"; None se non si sa."""
    chiamate = progetto.chiamate.get(funzione, [])
    if not chiamate or any(not isinstance(c.genitore, ast.Call) or c.genitore.func is not c for c in progetto.citazioni[funzione]) or progetto.nominata(funzione):
        return None
    esito = set()
    for c in chiamate:
        chi, nullo = progetto.ambito(c)[1], parametro_nullo(progetto, c)
        if chi is None:
            return None
        da = progetto.chiamanti_per_nullo(*nullo) if nullo else None
        esito |= {p for f in ([chi] if da is None else da) for p in pagine.get(f, ())}
    return esito


def parametro_nullo(progetto, nodo):
    """(funzione, parametro, vero se dev'essere None) se il pezzo di HTML sta in un ramo di "if parametro is None: ... else: ..."."""
    _, funzione, catena = progetto.ambito(nodo)
    precedente = nodo
    for x in catena:
        if funzione is None or x is funzione.nodo:
            return None
        if isinstance(x, ast.If) and isinstance(x.test, ast.Compare) and len(x.test.ops) == 1 and isinstance(x.test.ops[0], (ast.Is, ast.IsNot)):
            a, b = x.test.left, x.test.comparators[0]
            if isinstance(a, ast.Name) and a.id in funzione.parametri and isinstance(b, ast.Constant) and b.value is None:
                ramo = any(precedente is y for y in x.body)
                if ramo or any(precedente is y for y in x.orelse):
                    return funzione, a.id, ramo is isinstance(x.test.ops[0], ast.Is)
        precedente = x
    return None


def pagine_dei_filtri(progetto, rotte):
    """{funzione: pagine} per l'HTML che un filtro (BaseHTTPMiddleware) aggiunge alle risposte di certi indirizzi.

    Vale solo se il filtro lascia passare la risposta com'e' quando la sua unica regola non corrisponde all'indirizzo.
    """
    esito = defaultdict(set)
    for m in progetto.moduli.values():
        for nome, classe in m.classi.items():
            filtro = m.funzioni.get(f"{nome}.dispatch")
            if filtro is None or not any(isinstance(b, ast.Name) and b.id == "BaseHTTPMiddleware" for b in classe.bases):
                continue
            confronti = [(x.targets[0].id, x.value.func.value.id) for x in filtro.nodi if isinstance(x, ast.Assign) and isinstance(x.targets[0], ast.Name)
                         and re.fullmatch(r"\w+\.(full)?match\(request\.url\.path\)", codice_di(x.value))]
            if len(confronti) != 1:
                continue
            trovato, regole = confronti[0][0], m.assegnati.get(confronti[0][1], [])
            esce = any(isinstance(x, ast.If) and isinstance(x.body[0], ast.Return) and codice_di(x.body[0]) == "return response"
                       and f"not {trovato}" in [codice_di(v) for v in (x.test.values if isinstance(x.test, ast.BoolOp) and isinstance(x.test.op, ast.Or) else [x.test])]
                       for x in filtro.nodo.body)
            if len(filtro.assegnati[trovato]) != 1 or not esce or len(regole) != 1 or not re.fullmatch(r"re\.compile\('.*'\)", codice_di(regole[0])):
                continue
            forma = re.compile(regole[0].args[0].value)
            pagine = {r["percorso"] for r in rotte if r["metodo"] == "GET" and forma.match(re.sub(r"\{\w+\}", "1", r["schema"]))}
            for f in progetto.raggiunte(filtro):
                if f is not filtro:
                    esito[f] |= pagine
    return esito


def senza_il_guscio(progetto, gestori, raggiunte, visitatore=False):
    """{(gestore, funzione)}: funzioni che il gestore non raggiunge mai perche' una scelta su un parametro le esclude.

    La scelta e' scritta cosi': "if not parametro: return g()", poi il resto. Chi passa sempre quel parametro pieno non
    arriva a g; chi non lo passa mai, o lo passa vuoto, non arriva al resto. Vale anche "if not parametro: parametro = g()",
    il valore predefinito: li' il resto lo raggiungono tutti.
    """
    esito = set()
    for h in progetto.funzioni:
        for n, x in enumerate(h.nodo.body):
            if not (isinstance(x, ast.If) and not x.orelse and isinstance(x.test, ast.UnaryOp) and isinstance(x.test.op, ast.Not) and isinstance(x.test.operand, ast.Name)
                    and x.test.operand.id in h.parametri):
                continue
            nome, esce = x.test.operand.id, isinstance(x.body[-1], ast.Return)
            dentro = {id(d) for y in x.body for d in cammina(y)}
            if any(id(y) not in dentro for y in h.nodi if isinstance(y, ast.Name) and y.id == nome and not isinstance(y.ctx, ast.Load)):
                continue  # prima della scelta, o dopo, il parametro cambia
            if not esce and any(isinstance(y, (ast.Return, ast.Raise)) for z in x.body for y in cammina(z)):
                continue
            vuoto, resto = [{id(d) for y in ramo for d in cammina(y)} for ramo in (x.body, h.nodo.body[n + 1:])]
            for ramo, chi in ((vuoto, progetto.con_parametro_vuoto(h, nome, visitatore=visitatore)), (resto, progetto.con_parametro_pieno(h, nome) if esce else None)):
                if chi is None:
                    continue
                # solo le funzioni che h nomina in questo ramo e da nessun'altra parte
                tolte = {g for g in progetto.riferimenti(h) if (usi := [c for c in progetto.citazioni[g] if progetto.ambito(c)[1] is h]) and all(id(c) in ramo for c in usi)}
                for f in gestori if tolte else ():
                    viste = raggiunte(f)
                    if h not in viste or chi & set(viste):
                        continue
                    restano, coda = {f}, [f]  # senza quel passaggio, che cosa resta raggiungibile?
                    while coda:
                        k = coda.pop()
                        vicine = progetto.larghe(k) if raggiunte == progetto.raggiunte_larghe else set(progetto.riferimenti(k))
                        nuove = vicine - (tolte if k is h else set()) - restano
                        restano |= nuove
                        coda += nuove
                    esito |= {(f, k) for k in set(viste) - restano}
            break
    return esito


def tipi_di_contenuto(progetto):
    """{etichetta: [(file, funzione)]}: cio' che public_response di ogni tipo puo' usare. Un'etichetta doppia non vale."""
    esito, viste = {}, Counter()
    for m in progetto.moduli.values():
        for nome, classe in m.classi.items():
            pagina = m.funzioni.get(f"{nome}.public_response")
            etichetta = next((x.value.value for x in classe.body if isinstance(x, ast.Assign) and isinstance(x.targets[0], ast.Name)
                              and x.targets[0].id == "label" and isinstance(x.value, ast.Constant)), None)
            if pagina and etichetta:
                viste[etichetta] += 1
                esito[etichetta] = sorted((f.modulo.file, f.nome) for f in progetto.raggiunte(pagina))
    return {k: v for k, v in esito.items() if viste[k] == 1}


def pagina_di_errore(f):
    """True se la funzione risponde sempre con il codice dell'errore ricevuto (status_code=exc.status_code), False se sempre con 200, None se non si legge."""
    ritorni = [x.value for x in f.nodi if isinstance(x, ast.Return)] if f else []
    if not ritorni or not all(isinstance(r, ast.Call) and getattr(r.func, "id", "") == "HTMLResponse" and None not in {k.arg for k in r.keywords} and len(r.args) < 2 for r in ritorni):
        return None
    stati = [next((k.value for k in r.keywords if k.arg == "status_code"), None) for r in ritorni]
    if all(s is None for s in stati):
        return False
    return True if all(isinstance(s, ast.Attribute) and s.attr == "status_code" and isinstance(s.value, ast.Name) and s.value.id in f.parametri for s in stati) else None


def contenitori_chiusi(progetto, radice):
    """(chiusi, unici): id e classi scritti in un punto solo; "chiusi" se non hanno parti dinamiche dentro: cio' che contengono e' tutto li'.

    Un nome citato anche altrove, fuori da un selettore CSS, non conta: potrebbe essere un altro contenitore.
    """
    scritti, aperti = Counter(), set()
    for nodo in progetto.posti:
        nomi = {*nodo["classi"], nodo["id"]} - {None, ""}
        scritti.update(nomi)
        aperti |= nomi if nodo["aperto"] else set()
    testi = [m.testo for m in progetto.moduli.values()]
    testi += [f.read_text(encoding="utf-8") for c in ("static", "templates") for f in (radice / c).rglob("*") if f.suffix in (".html", ".js")]
    citati = Counter(x for t in testi for x in re.findall(r"(?<![\w.#-])[A-Za-z][\w-]*", t))
    unici = {n for n, volte in scritti.items() if volte == 1 and citati[n] == 1}
    return unici - aperti, unici


def posto_scritto(nodo):
    """Il posto di un pulsante, senza i riferimenti del lettore."""
    return {**{k: nodo[k] for k in ("tag", "id", "classi", "intere")}, "sopra": [{k: n[k] for k in ("tag", "id", "classi")} for n in nodo["sopra"]]}


def pulito(testo):
    return " ".join(mostra(testo).split())[:160]


# Componenti di ui_shell: le loro voci si contano dove sono chiamati, con il testo vero.
COMUNI = {"top_actions", "logout_form"}


class Componenti:
    """Il posto dei pulsanti che top_actions e logout_form scrivono per chi le chiama."""

    def __init__(self, progetto, letti):
        self.progetto, self.modulo, self.pulsante, self.link, self.classe = progetto, None, None, None, None
        for nodo, _, lettore, _ in letti:
            funzione = progetto.ambito(nodo)[1]
            for e in lettore.elementi if funzione and funzione.nome in COMUNI else ():
                if funzione.nome == "logout_form" and e["tipo"] == "pulsante di invio":
                    self.pulsante, self.classe = e["posto"], funzione.predefiniti.get("css_class")
                elif funzione.nome == "top_actions" and e["tipo"] == "link":
                    self.link = e["posto"]

    def uscita(self, chiamata, classe=()):
        if self.pulsante is None:
            return []
        classe = next(iter(classe), None) or next((k.value for k in chiamata.keywords if k.arg == "css_class"), self.classe)
        posto = self.pulsante
        if isinstance(classe, ast.Constant) and isinstance(classe.value, str):
            posto = {**posto, "classi": classe.value.split(), "intere": True}
        return self.progetto.posti_di(chiamata, posto)

    def collegamento(self, chiamata):
        return self.progetto.posti_di(chiamata, self.link)


USCITA = {"tipo": "pulsante di invio", "metodo": "POST", "destinazione": "/logout", "csrf": None}


def elementi_python(progetto):
    """Voci grezze da tutti i moduli Python e frammenti che il parser non ha letto."""
    voci, irrisolti, progetto.posti = [], [], []
    # Prima una lettura di tutto il progetto: un pezzo di HTML puo' finire in una pagina scritta in un altro modulo.
    comuni = Componenti(progetto, [x for m in progetto.moduli.values() for x in frammenti(progetto, m)])
    for m in progetto.moduli.values():
        for nodo, parti, lettore, testo in frammenti(progetto, m):
            _, funzione, _ = progetto.ambito(nodo)
            prime = len(voci)
            progetto.posti += lettore.posti
            righe, condizioni = Righe(m.righe, nodo.lineno, nodo.end_lineno), progetto.condizioni(nodo)
            if lettore.scelta:  # uno dei due rami di tag_a_meta
                condizioni = progetto.suppone(*lettore.scelta, condizioni)
                if condizioni is None:
                    continue
            attesi = len(re.findall(r"<(?:a|area|button|form)\b", re.sub(r"(?s)<script\b.*?</script>|<!--.*?-->", "", testo)))
            if lettore.avvii < attesi:
                irrisolti.append({"file": m.file, "riga": nodo.lineno, "motivo": "tag spezzato fra piu' stringhe"})

            def alternative(valore, legami=None):
                nodi = [parti[int(p)] if i % 2 else p for i, p in enumerate(SEGNO.split(valore))]
                return progetto.unisci([p for p in nodi if p != ""], legami or condizioni)

            for e in lettore.elementi:
                e["riga"] = righe.trova(e["grezzo"])
                e["valori"] = {k: v for i in SEGNO.findall(e["testo"]) for k, v in progetto.testi_noti(parti[int(i)]).items()}
                e["nodi_testo"] = [parti[int(i)] for i in SEGNO.findall(e["testo"])]
                e["progetto"], e["parti"] = progetto, parti
                e["nomi"] = nomi_del_pulsante(progetto, e, parti, alternative)
                e.setdefault("csrf", None)
                e["sorgente"] = m.testo
                e["posti"] = [p for x in classi_possibili(attributi_innocui(e["posto"], e["attributi"], alternative), e["attributi"].get("class", ""), alternative) for p in progetto.posti_di(nodo, x)]
                if e["tipo"] == "modulo":
                    campi = {t for c in e["campi"] for t, _ in alternative(c)}
                    e["csrf"] = "csrf_token" in campi or any(progetto.cita_csrf(parti[i]) for i in e["segni"])
                    e["alternative"] = alternative(e["attributi"].get("action", ""))
                voci += espandi(e, alternative, m.file, funzione)
            for codice, grezzo in lettore.scritti:
                for e in html_in_script(codice):
                    e.pop("posto")  # lo script puo' metterlo ovunque
                    e.update(riga=righe.trova(e["grezzo"]), csrf=None, sorgente="")
                    ramo = e.pop("ramo", None)
                    ramo = (SEGNO.sub(din("x"), ramo[0]), ramo[1]) if ramo else None
                    if e["tipo"] == "modulo":
                        e["csrf"], e["alternative"] = "csrf_token" in e["campi"], alternative(e["attributi"].get("action", ""))
                    voci += [{**v, "ramo": ramo, "nota": "; ".join(filter(None, [v["nota"], "HTML creato da JavaScript"]))}
                             for v in espandi(e, alternative, m.file, funzione)]
                codice = SEGNO.sub(lambda s: din(codice_di(parti[int(s[1])])), codice)
                voci += chiamate_js(codice, m.file, righe.trova(grezzo), funzione)
            if funzione is None:
                for v in voci[prime:]:
                    v["costante"] = costante_di(m, nodo)
            for v in voci[prime:]:
                v["nodo"] = nodo
        for nodo in m.nodi:  # top_actions(("/percorso", "Testo"), ...) e logout_form("Testo")
            chiamata = (getattr(nodo.func, "id", "") or getattr(nodo.func, "attr", "")) if isinstance(nodo, ast.Call) else ""
            _, funzione, _ = progetto.ambito(nodo) if chiamata in COMUNI else (None, None, None)
            if funzione and funzione.nome in COMUNI:
                continue
            if chiamata == "logout_form":
                voci.append({**USCITA, "file": m.file, "riga": nodo.lineno, "funzione": funzione,
                             "punto": nodo, "testo": progetto.risolvi(nodo.args[0])[0][0], "posti": comuni.uscita(nodo, nodo.args[1:2])})
            if chiamata == "top_actions":
                for a, da_elenco in [(b, c) for x in nodo.args for b, c in ([(x, False)] if not isinstance(x, ast.Starred) else [(y, True) for y in progetto.coppie(x.value) or [x]])]:
                    if isinstance(a, ast.Tuple) and len(a.elts) == 2:
                        for dest, legami in progetto.risolvi(a.elts[0]):
                            come = USCITA if dest == "/logout" else {"tipo": "link", "metodo": "GET", "destinazione": dest, "csrf": None}
                            voci.append({**come, "file": m.file, "riga": a.lineno, "funzione": funzione, "punto": nodo,
                                         "coppia": a if da_elenco else None, "testo": progetto.risolvi(a.elts[1], legami)[0][0],
                                         "posti": comuni.uscita(nodo) if dest == "/logout" else comuni.collegamento(nodo)})
                    else:
                        irrisolti.append({"file": m.file, "riga": a.lineno, "motivo": "top_actions con argomento non letterale"})
    return voci, irrisolti


def nomi_del_pulsante(progetto, e, parti, alternative):
    """Gli aria-label che il codice scrive con un attributo dinamico; [] se non ce ne sono o non si leggono tutti."""
    if "aria-label" in e["attributi"] or e["tipo"] not in ("pulsante", "pulsante di invio", "link"):
        return []
    solo, trovati = SEGNO.fullmatch(e["testo"].strip()), []
    for n in dict.fromkeys(n for k in e["attributi"] for n in SEGNO.findall(k)):
        nomi = progetto.nomi_accessibili(parti[int(n)], parti[int(solo[1])] if solo else None)
        if not nomi and any(DIN.search(t) or "aria-label" in t for t, _ in alternative(f"\ue000{n}\ue001")):
            return []
        trovati += nomi
    return trovati


def attributi_innocui(posto, attributi, alternative):
    """Lo stesso posto con classi e id certi, se ogni attributo dinamico e' scritto per intero e non li tocca: {' aria-current="page"' if ... else ''}."""
    dinamici = [k for k in attributi if SEGNO.search(k)]
    scritte = attributi.get("class", "") + attributi.get("id", "")
    if posto["intere"] or not dinamici or SEGNO.search(scritte) or DIN.search(scritte) or any(DIN.search(k) for k in attributi):
        return posto
    if any(DIN.search(t) or re.search(r"\b(class|id)\s*=", t) for k in dinamici for t, _ in alternative(k)):
        return posto
    return {**posto, "intere": True, "id": attributi.get("id", "")}


def classi_possibili(posto, scritte, alternative):
    """Un posto per ogni valore della classe, se il codice li scrive tutti: class="voce{' scelta' if x else ''}"."""
    if posto["intere"] or not SEGNO.search(scritte):
        return [posto]
    valori = {t for t, _ in alternative(scritte)}
    if len(valori) > 6 or any(DIN.search(t) for t in valori):
        return [posto]
    return [{**posto, "classi": t.split(), "intere": True} for t in sorted(valori)]


GRUPPI = itertools.count(1)
TESTI_MASSIMI = 40
SENZA_ELENCO = "etichette non ricavabili tutte dal codice"


def etichette(alternative, scritta, legami=None):
    """(testi del pulsante, vero se sono di sicuro tutti). Un testo con dentro un altro link o pulsante non e' un'etichetta: il codice riusa la stessa variabile."""
    testi = list(dict.fromkeys(t for t, _ in alternative(scritta, legami)))
    veri = [t for t in testi if not re.search(r"<(a|button|form|input|summary)\b", DIN.sub("", t))]
    return veri[:TESTI_MASSIMI] or testi[:1], len(veri) == len(testi) <= TESTI_MASSIMI


def espandi(e, alternative, file, funzione):
    """Una voce per ogni destinazione possibile dell'elemento."""
    e["gruppo"] = next(GRUPPI)
    intero = SEGNO.fullmatch(e["attributi"].get({"link": "href", "modulo": "action"}.get(e["tipo"], ""), ""))
    origine = e["parti"][int(intero[1])] if intero and "parti" in e else None
    while isinstance(origine, ast.FormattedValue) or isinstance(origine, ast.Call) and getattr(origine.func, "id", "") in PASSANTI and len(origine.args) == 1:
        origine = origine.value if isinstance(origine, ast.FormattedValue) else origine.args[0]
    attributi, modulo, tipo = e["attributi"], e.get("modulo"), e["tipo"]
    comune = {"tipo": tipo, "file": file, "riga": e["riga"], "funzione": funzione, "csrf": e["csrf"], "nota": "",
              "indirizzi": e["progetto"].destinazioni_dell_elenco(origine) if origine is not None else [],
              "da_parametro": origine.id if isinstance(origine, ast.Name) and funzione and origine.id in funzione.parametri else ""}
    metodo, destinazioni = "GET", None
    if "destinazione" in e:
        metodo, destinazioni = e["metodo"], alternative(e["destinazione"])
    elif tipo == "link":
        destinazioni = alternative(attributi["href"]) if "href" in attributi else None
        comune["nota"] = "" if "href" in attributi else "link senza href"
    elif tipo == "modulo":
        metodo = alternative(attributi.get("method", "get") or "get")[0][0].upper()
        destinazioni = e["alternative"]
        comune["nota"] = "" if e["chiuso"] else "modulo chiuso in un'altra stringa"
    elif tipo == "pulsante di invio":
        if "formaction" in attributi:
            destinazioni = alternative(attributi["formaction"])
        elif modulo:
            destinazioni = modulo.get("alternative") or alternative(modulo["attributi"].get("action", ""))
        else:
            comune["nota"] = "modulo aperto in un'altra stringa" if "form" not in attributi else "modulo collegato con form="
        if modulo:
            metodo = alternative(attributi.get("formmethod") or modulo["attributi"].get("method", "get") or "get")[0][0].upper()
    else:
        comune["nota"] = "azione JavaScript o nessuna azione"
    if "href" in attributi and attributi["href"] == "" or (tipo == "modulo" and "action" not in attributi):
        comune["nota"] = (comune["nota"] + "; " if comune["nota"] else "") + "punta alla pagina corrente"
    etichetta = e["testo"].strip() or attributi.get("aria-label") or attributi.get("title") or ""
    contenitore = attributi if tipo == "modulo" else modulo["attributi"] if tipo == "pulsante di invio" and modulo else {}
    script = any(k.startswith("data-") and f"[{k}" in e.get("sorgente", "") for k in contenitore)
    comune["inviato_da_script"] = script
    comune["posti"] = e.get("posti") or ([e["posto"]] if e.get("posto") else [])
    comune["modulo_tag"] = modulo.get("gruppo") if modulo and tipo != "modulo" else None
    # Un pezzo dinamico al posto di un attributo puo' essere un aria-label che non si legge.
    comune["nome_ignoto"] = any(DIN.search(t) or "aria-label" in t for k in attributi if SEGNO.search(k) or DIN.search(k) for t, _ in alternative(k))
    comune["valori"] = e.get("valori", {})
    comune["solo_titolo"] = not (e["testo"].strip() or attributi.get("aria-label"))  # il browser non lo vede come testo
    if tipo == "modulo" and "method" not in attributi:
        motivo = "method assente: inviato da uno script, in GET se lo script non parte" if script else "method assente: invia in GET"
        comune["nota"] = "; ".join(filter(None, [comune["nota"], motivo]))
    if destinazioni is None:
        testi, tutte = etichette(alternative, etichetta)  # "Salva bozza" e "Pubblica" sono due pulsanti anche qui
        return [{**comune, "metodo": "", "destinazione": None, "testo": x, "elenco_certo": tutte} for x in testi]
    esito, viste = [], set()
    casi = []
    for d, legami in destinazioni:
        testi, tutte = etichette(alternative, etichetta, legami)
        # "Accendi" e "Spegni" sono due cose da provare anche se nascono dallo stesso tag.
        casi += [(d, legami, t, tutte) for t in testi]
    for d, legami, testo, tutte in casi:
        forma = (DIN.sub("\ue010\ue011", d), testo)
        if forma not in viste:  # {id} e {row['id']} sono la stessa destinazione
            viste.add(forma)
            valori = {k: v for n in e.get("nodi_testo", ()) for k, v in e["progetto"].testi_del_giro(n, legami).items()}
            esito.append({**comune, "metodo": metodo, "destinazione": d, "testo": testo, "elenco_certo": tutte,
                          "valori": {**comune["valori"], **valori}, "nomi": nomi_con_testo(e.get("nomi", ()), testo),
                          "nome_accessibile": alternative(attributi.get("aria-label", ""), legami)[0][0],
                          # le voci di un ciclo appaiono tutte: una rotta valida non ne scusa un'altra
                          "gruppo": (e["gruppo"], *(x for x in legami.items() if x[0][0] == "ciclo"))})
    return esito


def nomi_con_testo(nomi, testo):
    """I nomi accessibili di questa voce, con il suo testo al posto della variabile. Un nome che puo' mancare lascia il testo visibile."""
    return list(dict.fromkeys("".join(testo.strip() if p is None else p for p in pezzi_) if pezzi_ else testo for pezzi_ in nomi))


def chiamate_js(codice, file, riga, funzione):
    esito = []
    for m in JS_PERCORSO.finditer(codice):
        coda = codice[m.end():m.end() + 200]
        metodo = re.match(r"""\s*,\s*\{[^}]*?method\s*:\s*["'](\w+)""", coda)
        esito.append({"tipo": "chiamata JavaScript", "gruppo": None, "file": file, "riga": riga, "funzione": funzione, "csrf": None,
                      "metodo": metodo[1].upper() if metodo else "POST" if m[1] == "sendBeacon" else "GET",
                      "destinazione": re.sub(r"\$\{([^}]*)\}", lambda x: din(x[1]), m[2]), "testo": m[1].split("=")[0].strip(), "nota": ""})
    return esito


def elementi_file(radice: Path):
    """Voci da templates/ e static/ (HTML e JavaScript non minificato)."""
    voci = []
    for cartella, schema in (("templates", "*.html"), ("static", "*.html"), ("static", "*.js")):
        for file in sorted((radice / cartella).rglob(schema)):
            rel, testo = file.relative_to(radice).as_posix(), file.read_text(encoding="utf-8")
            if file.name.endswith(".min.js"):
                continue
            if schema == "*.js":
                for n, riga in enumerate(testo.splitlines(), 1):
                    voci += chiamate_js(riga, rel, n, None)
                continue
            segnato = re.sub(r"\{%.*?%\}", "", re.sub(r"\{\{\s*(.*?)\s*\}\}", lambda m: din(m[1]).replace('"', "'"), testo), flags=re.S)
            righe, lettore = Righe(testo.splitlines(), 1, testo.count("\n") + 1), LettoreHTML(segnato)
            for e in lettore.elementi:
                e["riga"] = righe.trova(e["grezzo"])
                e["csrf"] = "csrf_token" in e["campi"] if e["tipo"] == "modulo" else None
                e["alternative"] = [(e["attributi"].get("action", ""), {})]
                voci += espandi(e, lambda v, leg=None: [(v, leg or {})], rel, None)
            for codice, grezzo in lettore.scritti:
                voci += chiamate_js(codice, rel, righe.trova(grezzo), None)
    return voci


def classifica(voce, rotte, radice, pagine):
    """Aggiunge a una voce lo stato della destinazione e la rotta trovata."""
    d = voce["destinazione"]
    if d is None:
        return SCONOSCIUTO if "stringa" in voce["nota"] or "form=" in voce["nota"] else "nessuna destinazione", None
    d = d.strip()
    if d.startswith("#"):
        return "ancora nella pagina", None
    schema = re.match(r"([a-z][a-z0-9+.-]*):", d, re.I)
    if schema and schema[1].lower() not in ("http", "https"):
        return "esterna", None
    if schema:
        parti = urlsplit(d)
        if parti.netloc.lower() not in HOST_INTERNI:
            return ("dinamica" if DIN.search(parti.netloc) else "esterna"), None
        d = parti.path or "/"
    if d.startswith("//"):
        return "esterna", None
    if d == "" or d.startswith("?"):
        proprie = [r for p in pagine for r, _ in rotte.voci if r["percorso"] == p and r["metodo"] == voce["metodo"]]
        return ("trovata", proprie[0]) if proprie else (SCONOSCIUTO, None)
    senza_base = re.match("\ue010[^\ue011]*\ue011(?:://\ue010[^\ue011]*\ue011)?(/[^/].*)", d, re.S)
    if senza_base:  # {base}/percorso: la base puo' essere un dominio o un prefisso
        rotta, stato, _ = rotte.cerca(voce["metodo"], senza_base[1])
        return ("compatibile", rotta) if stato in ("trovata", "compatibile") else ("dinamica", None)
    if not d.startswith("/"):
        if DIN.match(d):
            return "dinamica", None
        if not voce["file"].startswith("static/"):
            return "relativa", None
        d = urljoin("/" + voce["file"], d)
    percorso = d.split("?")[0].split("#")[0]
    for base in ("/static", "/uploads"):
        if percorso.startswith(base + "/"):
            if DIN.search(percorso) or base == "/uploads":
                return "dinamica", None
            return ("file statico" if (radice / percorso.lstrip("/")).is_file() else "file statico assente"), None
    if percorso in FUORI_ROTTE:
        return "trovata", None
    rotta, stato, altri = rotte.cerca(voce["metodo"], d)
    if stato == "metodo errato":
        voce["nota"] = "; ".join(filter(None, [voce["nota"], "la rotta accetta solo " + ", ".join(sorted(altri))]))
    return stato, rotta


ALCUNI = "assente solo in alcune combinazioni"
ROTTI = {"assente", "metodo errato", "solo rotta generica", "file statico assente"}


def test_esistenti(radice, rotte, permessi):
    """{(metodo, percorso): file di test che nominano la rotta}. Nominare non e' provare."""
    esito = defaultdict(set)
    instradatore = Instradatore(rotte)
    for file in sorted((radice / "tests").glob("test_*.py")):
        if file.name == "test_button_matrix.py":
            continue
        albero = ast.parse(file.read_text(encoding="utf-8-sig"))
        for nodo in cammina(albero, segna_genitore=True):
            if isinstance(nodo, ast.JoinedStr):
                testo = "".join(v.value if isinstance(v, ast.Constant) else din("x") for v in nodo.values)
            elif isinstance(nodo, ast.Constant) and isinstance(nodo.value, str) and not isinstance(nodo.genitore, ast.JoinedStr):
                testo = re.sub(r"\{(\w+)\}", lambda m: din(m[1]), nodo.value)
            else:
                continue
            if not re.match(r"/[\w\ue010]\S*$", testo):
                continue
            g = nodo.genitore
            verbo = g.func.attr.upper() if isinstance(g, ast.Call) and isinstance(g.func, ast.Attribute) else ""
            for metodo in [verbo] if verbo in ("GET", "POST", "PUT", "PATCH", "DELETE", "HEAD") else {r["metodo"] for r in rotte}:
                rotta, stato, _ = instradatore.cerca(metodo, testo)
                if stato == "trovata" and rotta:
                    esito[rotta["metodo"], rotta["percorso"]].add(file.name)
    for chiave in permessi:
        esito[chiave].add("test_tenant_matrix.py")
    return esito


def impronta(prefisso, usati, *parti):
    base = prefisso + hashlib.sha256("|".join(map(str, parti)).encode()).hexdigest()[:8]
    usati[base] += 1
    return base if usati[base] == 1 else f"{base}-{usati[base]}"


def risponde_prima(prima, dopo):
    """Una rotta gia' registrata prende tutti gli indirizzi di quella dopo: /invito/{tipo}/{codice} prende anche /invito/studio/{codice}."""
    a, b = prima.split("/"), dopo.split("/")
    return len(a) == len(b) and all(x == y or x == "{}" and y and ":" not in y for x, y in zip(a, b))


def costruisci(radice: Path, progetto: Progetto, rotte: list[dict], avvisi=(), sha="") -> dict:
    permessi = leggi_permessi(radice / "tests" / "tenant_permissions.tsv")
    regole = leggi_regole(radice / "tests" / "tenant_permissions.tsv")
    per_file = {m.file: m for m in progetto.moduli.values()}
    gestori, coperti, usati, viste = defaultdict(set), {}, Counter(), {}
    for r in rotte:
        try:
            r["file"] = Path(r["file"]).resolve().relative_to(radice.resolve()).as_posix() if r["file"] else ""
        except ValueError:
            r["file"] = "libreria: " + Path(r["file"]).name
        m = per_file.get(r["file"])
        r["codice"] = m.funzioni.get(r["funzione"]) if m else None
        if r["codice"]:
            r["riga"] = r["codice"].nodo.lineno
        forma = (r["metodo"], re.sub(r"\{\w+\}", "{}", r["schema"]))
        r["coperta_da"] = viste.get(forma) or next((dove for (metodo, prima), dove in viste.items() if metodo == r["metodo"] and risponde_prima(prima, r["schema"])), "")
        if r["codice"] and not r["coperta_da"]:
            gestori[r["codice"]].add(r["percorso"])
        elif r["codice"]:
            coperti[r["codice"]] = f"la rotta {r['metodo']} {r['percorso']} non risponde mai: prima risponde {r['coperta_da']}"
        if not r["condizione"]:
            viste.setdefault(forma, f"{r['file']}:{r['riga']} {r['funzione']}")
        ruoli = permessi.get((r["metodo"], r["percorso"]))
        dal_codice, fonte = ruoli_dal_codice(progetto, r["codice"], r["percorso"])
        r["ruoli"], r["fonte_ruoli"] = (ruoli, "tests/tenant_permissions.tsv") if ruoli else (dal_codice, fonte)
        motivo = REGOLE_SULLA_RISORSA.get(regole.get((r["metodo"], r["percorso"])))
        if motivo and dal_codice is None:  # la regola del TSV dice gia' che c'e' un controllo: si cerca anche piu' in fondo
            dal_codice, _ = ruoli_dal_codice(progetto, r["codice"], r["percorso"], True)
        if ruoli and motivo and set(dal_codice or ()) - set(ruoli):
            r["ruoli"] = ruoli = ruoli_ordinati({*ruoli, *dal_codice})
            r["fonte_ruoli"] = f"tests/tenant_permissions.tsv, piu' i ruoli di require_any_role: {motivo}"
        # Il TSV usa risorse di una sola cantina: chi possiede la propria puo' avere altri ruoli.
        r["ruoli_in_piu_nel_codice"] = [x for x in dal_codice or [] if ruoli and x not in ruoli]
        if r["metodo"] == "MOUNT":
            r["ruoli"], r["fonte_ruoli"], r["ruoli_in_piu_nel_codice"] = None, "cartella di file", []
        r["csrf_server"] = controllo_csrf(progetto, r["codice"]) if r["metodo"] in ("POST", "PUT", "PATCH", "DELETE") else ""
        r["id"] = impronta("R-", usati, r["metodo"], r["percorso"], r["file"], r["funzione"])
    attive = [r for r in rotte if not r["coperta_da"]]
    instradatore = Instradatore(attive)
    pagine = pagine_per_funzione(progetto, gestori)
    for f, percorsi in pagine_dei_filtri(progetto, attive).items():
        pagine[f] |= percorsi
    ruoli_pagina = defaultdict(list)
    for r in attive:
        ruoli_pagina[r["percorso"]].append(r["ruoli"])
    provate = test_esistenti(radice, attive, permessi)

    voci, irrisolti = elementi_python(progetto)
    voci += elementi_file(radice)
    usi = usi_costanti(progetto)
    guscio = {f.nome: set(progetto.raggiunte(f)) for f in progetto.funzioni if f.modulo.file == "qrfacile_app/ui_shell.py" and f.nome in ("page_app", "page_public")}
    interne = guscio["page_app"] - guscio["page_public"] if len(guscio) == 2 else set()
    while fuori := {f for f in interne if f.nome != "page_app" and any(progetto.ambito(c)[1] not in interne for c in progetto.citazioni[f])}:
        interne -= fuori  # logout_form() la usano anche altre pagine
    cambiati = sostituiti(progetto)
    cercate = {c for c, *_ in cambiati if solo_cercata(progetto, c)}
    tolte = tolte_qui(progetto)
    collegate, elementi, vive = defaultdict(int), [], raggiungibili(progetto, gestori)
    larghe, senza_uso = pagine_per_interfaccia(progetto, gestori), {}
    # Lo stesso elemento con una destinazione valida e una no dipende da una condizione.
    validi = set()
    for v in voci:
        v.setdefault("nota", "")
        stato, _ = classifica(dict(v), instradatore, radice, [])
        if stato in ("trovata", "compatibile") and v.get("gruppo"):
            validi.add(v.get("gruppo"))
    for v in voci:
        funzione, costante = v.pop("funzione"), v.get("costante")
        if funzione and funzione.nome in COMUNI and v["tipo"] != "modulo":
            continue  # gia' espanso nei punti di chiamata
        dove = sorted(pagine.get(funzione, ())) if funzione else sorted({p for x in usi.get(v.pop("costante", None), ()) for p in pagine.get(progetto.ambito(x)[1], ())})
        vuoto = parametro_vuoto(progetto, v["nodo"]) if funzione and v.get("nodo") else None
        chi = progetto.con_parametro_vuoto(*vuoto) if vuoto else None
        if chi is not None:  # le pagine che riempiono sempre quel parametro non mostrano mai questa voce
            dove = sorted({p for f in chi for p in pagine.get(f, ())})
        possibili = sorted(larghe.get(funzione, set()) - set(dove)) if funzione and chi is None else []
        pieno = parametro_pieno(progetto, v["nodo"]) if funzione and v.get("nodo") and chi is None else None
        riempiono = progetto.con_parametro_pieno(*pieno) if pieno else None
        if riempiono is not None and not possibili:  # le pagine che non riempiono mai quel parametro non mostrano questa voce
            dove = sorted({p for f in riempiono for p in pagine.get(f, ())} & set(dove))
        nullo = parametro_nullo(progetto, v["nodo"]) if chi is None and funzione and v.get("nodo") else None
        chi = progetto.chiamanti_per_nullo(*nullo) if nullo else None
        if chi is None and v.get("da_parametro") and v["destinazione"] and vuoto is None:
            chi = progetto.origini(funzione, v["da_parametro"], v["destinazione"]) or None  # nessuno trovato: resta il dubbio
        if chi is not None:  # solo le pagine di chi arriva a quel ramo
            certe, larghe_ = ({p for f in chi for p in dove_.get(f, ())} for dove_ in (pagine, larghe))
            dove, possibili = sorted(certe & set(dove)), sorted((larghe_ - certe) & {*dove, *possibili})
        elif funzione and not possibili and (qui := pagine_dalle_chiamate(progetto, funzione, pagine)):
            dove = [p for p in dove if p in qui]
        # Un metodo si puo' chiamare anche scrivendone il nome in getattr(): allora altre pagine non si escludono.
        solo_li = chi is not None and bool(possibili) and not any(progetto.nominata(f) for f in chi)
        if v["file"].startswith("static/") and v["file"].endswith(".html"):
            dove = ["/" + v["file"]]
        stato, rotta = classifica(v, instradatore, radice, dove)
        if stato in ROTTI and v.get("gruppo") in validi:
            stato = ALCUNI
        vivo, prova = "si", ""
        if v["file"].startswith("templates/"):
            vivo = "no: template mai caricato dal codice"
        elif funzione and funzione not in vive:
            vivo = "no: funzione non raggiunta da alcuna rotta"
            prova = senza_uso[funzione] = senza_uso.get(funzione) or "; ".join(filter(None, [coperti.get(funzione), perche_non_in_uso(progetto, funzione)]))
        elif funzione and v.get("nodo") and (ritorno := dopo_un_ritorno(progetto, v["nodo"])):
            vivo, prova = "no: codice scritto dopo la fine della funzione", f"{v['file']}:{ritorno} esce sempre prima"
        if vivo == "si" and funzione is None and costante in cercate:
            vivo, prova = "no: testo che la pagina cerca e sostituisce", "nessuna pagina lo scrive da questa costante"
        if vivo == "si" and v.get("nodo") is not None and testo_cercato(v["nodo"]):
            vivo, prova = "no: testo che la pagina cerca e sostituisce", "e' il primo argomento di replace(): nessuna pagina lo scrive da qui"
        if rotta and vivo == "si":
            collegate[rotta["id"]] += 1
        if v["file"].startswith("static/scopri/") or v["file"].startswith("static/") and dove:
            ruoli, fonte = list(RUOLI), "file statico pubblico"
        elif v["file"] == PAGINE_DI_ERRORE:
            ruoli, fonte = list(RUOLI), "pagina di errore: la vede chiunque"
        else:
            noti = [x for p in dove or possibili for x in ruoli_pagina[p]]
            certi = bool(noti) and all(noti)
            ruoli = ruoli_ordinati({r for x in noti for r in x}) if certi else None
            if ruoli and funzione in interne:  # page() usa page_app solo se riceve un ruolo
                ruoli = [r for r in ruoli if r != "visitatore"]
            fonte = "unione dei ruoli delle pagine che lo contengono" if certi and dove else "unione dei ruoli delle pagine che possono contenerlo" if certi else "pagina o ruoli non ricavabili"
        punto = v.get("nodo") or v.get("punto")
        punti = [x for x in (punto, v.get("coppia")) if x is not None] if funzione else []
        lato = next(filter(None, (chi_vede(progetto, x) for x in punti)), "")
        if not lato and pieno and pieno_solo_da_dentro(progetto, *pieno):
            lato = "dentro"
        for _, chi_cambia, e in cambiati:  # chi e' entrato trova un altro pulsante al posto di questo
            posti = v.get("posti") or []
            if dove and set(dove) <= pagine.get(chi_cambia, set()) and (v["testo"], v["destinazione"]) == (e["testo"].strip(), e["attributi"].get("href")) and posti and all(
                    p["intere"] and p["classi"] == e["posto"]["classi"] and (p["id"] or "") == e["posto"]["id"] for p in posti):
                lato = "fuori"
        if ruoli and lato:
            ruoli = [r for r in ruoli if (r == "visitatore") is (lato == "fuori")]
            fonte += "; solo per chi e' entrato" if lato == "dentro" else "; solo per il visitatore"
        ammessi = frozenset(RUOLI).intersection(*(progetto.ruoli_del_punto(x) for x in punti))
        if funzione is None and usi.get(costante):  # scritta fuori dalle funzioni: la vede chi arriva dove si usa
            ammessi = frozenset().union(*(progetto.ruoli_del_punto(x) for x in usi[costante]))
        if ruoli and set(ruoli) & ammessi and not set(ruoli) <= ammessi:
            fonte += f"; una condizione sul ruolo la toglie a {', '.join(r for r in ruoli if r not in ammessi)}"
            ruoli = [r for r in ruoli if r in ammessi]
        nome = funzione.nome if funzione else ""
        tolti = next((tolte[k] for k in chiavi_di_tolte_a(v["file"], v["destinazione"], pulito(v["testo"]), nome) if k in tolte), ())
        if ruoli and set(tolti) & set(ruoli):
            ruoli, fonte = [x for x in ruoli if x not in tolti], f"{fonte}; la pagina non la mostra a {', '.join(tolti)}"
        visibile = v.get("nome_accessibile") or v["testo"]
        # Un testo dinamico e' elencato del tutto solo se ogni suo valore e' scritto nel codice.
        incerto = v["tipo"] != "modulo" and (not v.get("elenco_certo", True) or any(p not in v.get("valori", {}) for p in DIN_INTERO.findall(visibile)))
        if incerto:
            v["nota"] = "; ".join(filter(None, [v["nota"], SENZA_ELENCO]))
        tag = v["gruppo"][0] if isinstance(v.get("gruppo"), tuple) else v.get("gruppo")
        elementi.append({
            "id": impronta("E-", usati, v["file"], v["tipo"], funzione.nome if funzione else "", v["testo"], v["destinazione"]),
            "tipo": v["tipo"], "file": v["file"], "riga": v["riga"], "funzione": funzione.nome if funzione else "", "_nodo": v.get("nodo"), "_funzione": funzione,
            "_testo": v["testo"], "_nome": v.get("nome_accessibile", ""), "_valori": v.get("valori", {}),
            "_muto": v.get("solo_titolo", False), "_destinazione": v["destinazione"], "_tag": tag,
"_elenco": v.get("coppia") is not None, "_posti": [posto_scritto(p) for p in v.get("posti") or []], "_modulo": v.get("modulo_tag"), "_nome_ignoto": v.get("nome_ignoto", False) and not v.get("nomi"),
            "_nomi": v.get("nomi", []),
            "_possibili": possibili, "_solo_possibili": solo_li, "_ramo": v.get("ramo"), "_errore": pagina_di_errore(funzione), "_risposta_di_errore": risposta_di_errore(progetto, punto) if funzione else None, "_indirizzi": v.get("indirizzi", []), "_da_parametro": bool(v.get("da_parametro")),
            "etichette_certe": not incerto,
            "_scritte": progetto.scritte(funzione, visibile) if funzione and not re.search(r"[^\W\d_]", DIN.sub("", visibile)) else None,
            "testo_dinamico": bool(DIN.search(v.get("nome_accessibile") or v["testo"])), "doppioni": [],
            "_pagine": dove, "pagine": (dove or possibili)[:12], "numero_pagine": len(dove or possibili), "testo": pulito(v["testo"]), "metodo": v["metodo"],
            "destinazione": None if v["destinazione"] is None else mostra(v["destinazione"]),
            "dinamica": bool(v["destinazione"] and DIN.search(v["destinazione"])),
            "stato_destinazione": stato, "rotta": f"{rotta['metodo']} {rotta['percorso']}" if rotta else "",
            "rotta_id": rotta["id"] if rotta else "", "ruoli": ruoli or SCONOSCIUTO, "fonte_ruoli": fonte,
            "ruoli_destinazione": (rotta["ruoli"] or SCONOSCIUTO) if rotta else SCONOSCIUTO,
            "csrf_nel_modulo": v["csrf"], "csrf_server": rotta["csrf_server"] if rotta else "",
            "in_uso": vivo, "prova_non_uso": prova, "nota": v["nota"], "inviato_da_script": v.get("inviato_da_script", False), "esito": ESITO, "sha_provato": "", "prova": "",
            "test_esistente": sorted(provate.get((rotta["metodo"], rotta["percorso"]), ())) if rotta else [],
            "esiti_per_ruolo": {}, "esito_altro_sha": "",
        })

    togli_pagine_senza_il_cercato(progetto, elementi, gestori)
    togli_pagine_dei_soli_entrati(elementi, pagine_per_funzione(progetto, gestori, visitatore=True))
    for e in elementi:
        del e["_nodo"], e["_funzione"]
    righe = righe_irraggiungibili(radice)
    for e in elementi:
        e["_dichiarata"] = next((n for n, r in enumerate(righe) if descrive(r, e)), None)
    elementi = unisci_doppioni(elementi)
    citazioni = altre_citazioni(progetto, instradatore)
    fuori = []
    mutanti = []
    for r in rotte:
        codice = r.pop("codice")
        r.pop("endpoint", None)
        r["link"] = collegate[r["id"]]
        r["citata_altrove"] = sorted(citazioni.get(r["id"], ()))[:5]
        r["scritture"] = scritture(progetto, codice) if codice and r["metodo"] in ("GET", "HEAD") else []
        if r["scritture"]:
            mutanti.append(r["id"])
        r["ruoli"] = r["ruoli"] or SCONOSCIUTO
        r["test_esistente"] = sorted(provate.get((r["metodo"], r["percorso"]), ())) if not r["coperta_da"] else []
        r.update(esito=ESITO, sha_provato="", prova="")
        fuori.append(r)

    usate = [e for e in elementi if e["in_uso"] == "si"]
    moduli_post = [e for e in elementi if e["tipo"] == "modulo" and e["metodo"] == "POST"]
    senza_token = [e for e in moduli_post if e["in_uso"] == "si" and not e["csrf_nel_modulo"]]
    con_opzione = {r["id"]: r["condizione"] for r in fuori if r["condizione"]}
    pagine_opzione = {r["percorso"] for r in fuori if r["condizione"]}
    controlli = {
        "etichette_non_ricavabili_dal_codice": [e["id"] for e in usate if not e["etichette_certe"]],
        "link_rotti_probabili": [e["id"] for e in usate if e["stato_destinazione"] in ROTTI],
        "link_rotti_codice_non_in_uso": [e["id"] for e in elementi if e["in_uso"] != "si" and e["stato_destinazione"] in ROTTI],
        "link_assenti_solo_in_alcune_combinazioni": [e["id"] for e in usate if e["stato_destinazione"] == ALCUNI],
        "link_verso_rotte_con_opzione": [e["id"] for e in usate if con_opzione.get(e["rotta_id"]) and e["pagine"]
                                         and not all(p in pagine_opzione for p in e["pagine"])],
        "destinazioni_dinamiche_non_risolte": [e["id"] for e in elementi if e["stato_destinazione"] in ("dinamica", "relativa", SCONOSCIUTO)],
        "moduli_post_senza_token": [e["id"] for e in senza_token],
        "moduli_post_senza_alcuna_protezione": [e["id"] for e in senza_token if e["csrf_server"] == "nessun controllo trovato"],
        "moduli_post_senza_token_ma_obbligatorio": [e["id"] for e in senza_token if e["csrf_server"] == "token obbligatorio"],
        "rotte_scrittura_senza_controllo_csrf": [r["id"] for r in fuori if not r["coperta_da"] and r["csrf_server"] == "nessun controllo trovato"],
        "get_che_modificano_dati": [r["id"] for r in fuori if r["id"] in mutanti and not r["coperta_da"]],
        "rotte_senza_link": [r["id"] for r in fuori if not r["link"] and not r["coperta_da"] and r["metodo"] != "MOUNT"],
        "ruoli_da_verificare_oltre_il_tsv": [r["id"] for r in fuori if r["ruoli_in_piu_nel_codice"] and not r["coperta_da"]],
        "rotte_coperte": [r["id"] for r in fuori if r["coperta_da"]],
    }
    conteggi = {
        "rotte": len(fuori), "rotte_nascoste_da_openapi": sum(not r["in_openapi"] and r["metodo"] != "MOUNT" for r in fuori),
        "rotte_solo_con_opzione": sum(bool(r["condizione"]) for r in fuori), "elementi": len(elementi),
        "elementi_doppi_uniti": sum(len(e["doppioni"]) for e in elementi), "elementi_in_uso": len(usate), "elementi_non_in_uso": len(elementi) - len(usate), "frammenti_non_letti": len(irrisolti),
        **{f"elementi_{k}": n for k, n in sorted(Counter(e["tipo"] for e in elementi).items())},
        **{k: len(v) for k, v in controlli.items()},
    }
    ruoli_del_modulo_di_uscita(elementi, irrisolti)
    chiusi, unici = contenitori_chiusi(progetto, radice)
    irraggiungibili, dubbie = leggi_irraggiungibili(radice, elementi)
    for e in elementi:
        e["_irraggiungibile"] = irraggiungibili.get(e["id"], "")
    effetti, senza_effetto = leggi_effetti(radice, elementi)
    return {"sha_codice": sha, "_chiusi": sorted(chiusi), "_unici": sorted(unici), "_tipi": tipi_di_contenuto(progetto), "_effetti": effetti, "conteggi": conteggi, "controlli": controlli, "rotte": fuori, "elementi": elementi,
            "frammenti_non_letti": irrisolti, "avvisi": [*avvisi, *dubbie, *senza_effetto]}


def ruoli_del_modulo_di_uscita(elementi, irrisolti):
    """Il modulo di logout_form lo vede solo chi vede uno dei pulsanti che lo scrivono. Se un pulsante o i suoi ruoli non si leggono, non si tocca."""
    moduli = [e for e in elementi if e["tipo"] == "modulo" and e["funzione"] == "logout_form" and e["in_uso"] == "si"]
    pulsanti = [e for e in elementi if e["in_uso"] == "si" and e["tipo"] == "pulsante di invio" and e["destinazione"] == USCITA["destinazione"] and not e["_modulo"]]
    if not pulsanti or any(e["ruoli"] == SCONOSCIUTO for e in pulsanti) or any("top_actions" in x["motivo"] for x in irrisolti):
        return
    vedono = {r for e in pulsanti for r in e["ruoli"]}
    for e in moduli:
        if e["ruoli"] != SCONOSCIUTO and (tolti := [r for r in e["ruoli"] if r not in vedono]):
            e["ruoli"] = [r for r in e["ruoli"] if r in vedono]
            e["fonte_ruoli"] += f"; nessun pulsante che scrive questo modulo e' per {', '.join(tolti)}"


FILE_EFFETTI = "g8_effetti_attesi.tsv"
CHIAVE_EFFETTO = ("file", "funzione", "testo", "destinazione")


def leggi_effetti(radice, elementi):
    """Le righe che dichiarano, per una voce e un ruolo, che l'effetto giusto del clic e' un rimando: [(riga)], piu' gli avvisi.

    Serve quando il server deve sempre rispondere cosi' a quel ruolo: il visitatore con la sessione scaduta che preme «Acquista»
    va all'accesso. La riga dice pagina, voce, ruolo, rimando, prova, controllo che la prova deve fare dopo il clic e motivo;
    se manca qualcosa, se la voce non e' una sola o se il ruolo non la vede, non vale.
    """
    file, esito, avvisi = radice / "tests" / FILE_EFFETTI, [], []
    if not file.is_file():
        return esito, avvisi
    with file.open(encoding="utf-8", newline="") as f:
        righe = list(csv.DictReader(f, delimiter="\t", quoting=csv.QUOTE_NONE))
    for r in righe:
        voci = [e for e in elementi if e["in_uso"] == "si" and e["tipo"] == "pulsante di invio" and all((e[k] or "") == r[k] for k in CHIAVE_EFFETTO)]
        vuote = [k for k in ("pagina", "ruolo", "verso", "prova", "controllo", "motivo") if not (r[k] or "").strip()]
        perche = f"manca {', '.join(vuote)}" if vuote else f"corrisponde a {len(voci)} voci" if len(voci) != 1 else \
            "quel ruolo non vede la voce" if r["ruolo"] not in voci[0]["ruoli"] else "la voce non sta in quella pagina" if r["pagina"] not in voci[0]["_pagine"] else ""
        if perche:
            avvisi.append(f"effetto atteso non accettato: «{r['testo']}» in {r['file']} {r['funzione']} per {r['ruolo']}: {perche}")
        else:
            esito.append({**r, "id": voci[0]["id"]})
    return esito, avvisi


FILE_IRRAGGIUNGIBILI = "g5_voci_irraggiungibili.tsv"
IRRAGGIUNGIBILE = "no: irraggiungibile, lo prova un test"
CHIAVE_VOCE = ("file", "funzione", "tipo", "testo", "metodo", "destinazione")


def righe_irraggiungibili(radice):
    file = radice / "tests" / FILE_IRRAGGIUNGIBILI
    if not file.is_file():
        return []
    with file.open(encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f, delimiter="\t", quoting=csv.QUOTE_NONE))


def descrive(riga, e):
    """La riga del file parla di questa voce, destinazione compresa: una variante con un altro indirizzo vuole la sua riga."""
    return e["in_uso"] == "si" and all((e[k] or "") == riga[k] or k in ("file", "funzione") and riga[k] == "*" for k in CHIAVE_VOCE)


def leggi_irraggiungibili(radice, elementi):
    """Voci che il codice sa scrivere ma nessuna pagina mostra: {id: motivo e test}, piu' gli avvisi sulle righe da correggere.

    Ogni riga del file descrive la voce con cio' che si legge nel codice, mai con l'ID, e nomina il test che
    fallisce se la voce diventa visibile. Se la voce non e' una sola, o il test non esiste, la riga non vale.
    """
    esito, avvisi = {}, []
    for r in righe_irraggiungibili(radice):
        voci = [e for e in elementi if descrive(r, e)]
        nome, _, funzione = r["test"].partition("::")
        test = radice / "tests" / nome
        esiste = bool(funzione) and test.is_file() and any(
            isinstance(x, ast.FunctionDef) and x.name == funzione for x in ast.parse(test.read_text(encoding="utf-8-sig")).body)
        ovunque = r["file"] == "*" and bool(voci)  # lo stesso pulsante scritto da piu' funzioni
        if len(voci) != 1 and not ovunque or not esiste or not r["motivo"].strip():
            perche = f"corrisponde a {len(voci)} voci" if len(voci) != 1 and not ovunque else f"il test {r['test']} non esiste" if not esiste else "manca il motivo"
            avvisi.append(f"voce irraggiungibile non accettata: «{r['testo']}» in {r['file']} {r['funzione']}: {perche}")
            continue
        esito.update({e["id"]: f"{r['motivo'].strip()} (tests/{r['test']})" for e in voci})
    return esito, avvisi


def separa_irraggiungibili(dati):
    """Toglie dalle voci in uso quelle irraggiungibili. Se una prova ne ha premuta una, il test sbaglia: resta in uso e si segnala."""
    avvisi = [a for a in dati["avvisi"] if not a.startswith("voce data per irraggiungibile")]
    for e in dati["elementi"]:
        if not e.get("_irraggiungibile"):
            continue
        premuta = bool(e["esiti_per_ruolo"])
        e["in_uso"], e["prova_non_uso"] = ("si", "") if premuta else (IRRAGGIUNGIBILE, e["_irraggiungibile"])
        if premuta:
            avvisi.append(f"voce data per irraggiungibile ma premuta da una prova: {e['id']} «{e['testo']}»")
    dati["avvisi"] = avvisi
    dati["conteggi"]["elementi_in_uso"] = sum(e["in_uso"] == "si" for e in dati["elementi"])
    dati["conteggi"]["elementi_irraggiungibili_tolti_da_quelli_in_uso"] = sum(e["in_uso"] == IRRAGGIUNGIBILE for e in dati["elementi"])


def stessa_richiesta(a, b):
    """Uguali, o varianti dello stesso tag che differiscono solo per un valore dinamico della query."""
    forma = [DIN.sub("{}", re.sub(r"\{[^{}]*\}", "{}", x["destinazione"] or "")) for x in (a, b)]
    if forma[0] == forma[1]:  # due destinazioni del tutto dinamiche si somigliano senza essere la stessa
        return not forma[0].startswith("{}") or a["destinazione"] == b["destinazione"]
    if any(a[k] != b[k] for k in ("file", "funzione", "tipo")) or not a["funzione"] and a["riga"] != b["riga"]:
        return False
    (via_a, _, query_a), (via_b, _, query_b) = (f.partition("?") for f in forma)
    coppie = [[tuple(p.partition("=")[::2]) for p in q.split("&")] for q in (query_a, query_b)]
    return (via_a == via_b and [k for k, _ in coppie[0]] == [k for k, _ in coppie[1]]
            and all(x == y or "{}" in (x, y) for (_, x), (_, y) in zip(*coppie)))


def unisci_doppioni(elementi):
    """Una sola voce per stessa pagina, testo e destinazione; le altre restano in "doppioni"."""
    esito, per_chiave = [], defaultdict(list)
    for e in elementi:
        # Senza testo o senza pagina nota non si sa se sono la stessa cosa, salvo due varianti dello stesso tag.
        # Un pulsante della testata scritto in un elenco sta in un altro posto della pagina: si prova da solo.
        luogo = ("testata",) if e.get("_elenco") else () if e["testo"] and e["_pagine"] else (e["file"], e["riga"])
        # Una voce dichiarata irraggiungibile non ne assorbe una che non lo e': sparirebbe con lei. Conta la riga che la dichiara.
        chiave = (tuple(e["_pagine"]), e["tipo"], e["_testo"], e["_nome"], e["metodo"], e["in_uso"], luogo, e.get("_ramo"), e.get("_dichiarata"))
        gemella = next((x for x in per_chiave[chiave] if stessa_richiesta(x, e)), None) if e["in_uso"] == "si" and e["destinazione"] else None
        if gemella:
            gemella["_posti"] = gemella["_posti"] + e["_posti"] if gemella["_posti"] and e["_posti"] else []  # uno ignoto li rende ignoti
            if SCONOSCIUTO not in (gemella["ruoli"], e["ruoli"]):  # una per il visitatore e una per chi e' entrato: insieme la vedono tutti
                gemella["ruoli"] = ruoli_ordinati({*gemella["ruoli"], *e["ruoli"]})
            gemella["doppioni"].append({k: e[k] for k in ("id", "file", "riga", "destinazione")})
        else:
            per_chiave[chiave].append(e)
            esito.append(e)
    return esito


def puo_essere_percorso(nodo):
    """Falso se il testo scritto ha di sicuro spazi o tag, o non comincia con "/": inutile cercarne i valori.

    I pezzi fissi restano tali e quali in ogni valore; solo un "a capo" in fondo non conta, come per "$".
    """
    if isinstance(nodo, ast.Constant):
        return True
    fissi = [v.value if isinstance(v, ast.Constant) else None for v in nodo.values]
    if fissi and fissi[0] is not None and not fissi[0].startswith("/"):
        return False
    if fissi and fissi[-1] is not None:
        fissi[-1] = fissi[-1].removesuffix("\n")
    return not any(re.search(r"[\s<>]", x) for x in fissi if x)


def altre_citazioni(progetto, instradatore):
    """Rotte nominate in redirect, email o altre stringhe: non sono link, ma non sono orfane."""
    esito = defaultdict(set)
    for m in progetto.moduli.values():
        for nodo in m.nodi:
            if not isinstance(nodo, (ast.JoinedStr, ast.Constant)) or isinstance(getattr(nodo, "genitore", None), (ast.JoinedStr, ast.Expr)):
                continue
            if isinstance(nodo, ast.Constant) and not (isinstance(nodo.value, str) and nodo.value.startswith("/")):
                continue
            if any(isinstance(x, ast.Call) and getattr(x.func, "attr", "") in ("get", "post", "put", "head", "delete", "add_api_route", "api_route")
                   and x.args and x.args[0] is nodo for x in [nodo.genitore]):
                continue  # e' la registrazione della rotta stessa
            if not puo_essere_percorso(nodo):
                continue
            for testo, _ in progetto.risolvi(nodo):
                testo = re.sub("^\ue010[^\ue011]*\ue011(?=/)", "", testo)
                if re.match(r"/\w[^\s<>]*$", DIN.sub("x", testo)):
                    rotta, stato, _ = instradatore.cerca("GET", testo)
                    if rotta and stato == "trovata":
                        esito[rotta["id"]].add(f"{m.file}:{nodo.lineno}")
    return esito


# --------------------------------------------------------------------------- esiti


class Prove:
    """Legge, senza eseguirlo, il codice delle prove: che cosa e' stato premuto e controllato."""

    def __init__(self, sorgenti: dict[str, str]):
        self.funzioni, self.costanti, self.contenitore = defaultdict(list), defaultdict(list), defaultdict(list)
        self.scritte_li = {}  # with -> costanti di testo del suo file
        for testo in sorgenti.values():
            albero = ast.parse(testo)
            del_file = {n.targets[0].id: n.value.value for n in albero.body if isinstance(n, ast.Assign) and isinstance(n.targets[0], ast.Name)
                        and isinstance(n.value, ast.Constant) and isinstance(n.value.value, str)}
            for nodo in cammina(albero):
                if isinstance(nodo, ast.FunctionDef):
                    self.funzioni[nodo.name].append(nodo)
                    for x in cammina(nodo):
                        if isinstance(x, ast.With):
                            self.contenitore[id(x)].append(nodo)
                            self.scritte_li[id(x)] = del_file
            for nodo in albero.body:
                if isinstance(nodo, ast.Assign) and isinstance(nodo.targets[0], ast.Name):
                    self.costanti[nodo.targets[0].id].append(nodo.value)
        # Il codice letto non cambia: ogni analisi si fa una volta sola, anche con migliaia di controlli.
        self._controlli, self._clic, self._preme, self._servite, self._nodi, self._effetto, self._nomi = {}, {}, {}, {}, {}, {}, {}

    def nodi(self, nodo):
        if id(nodo) not in self._nodi:
            self._nodi[id(nodo)] = cammina(nodo)
        return self._nodi[id(nodo)]

    def con_effetto(self, blocco):
        """Dopo l'ultimo clic del blocco c'e' un controllo dell'effetto?"""
        if id(blocco) not in self._effetto:
            self._effetto[id(blocco)] = self.controlla(blocco.body, self.ultimo_clic(blocco.body))
        return self._effetto[id(blocco)]

    def verifica_dopo(self, blocco, controllo):
        """Dopo l'ultimo clic il blocco contiene proprio "assert controllo", non dentro una condizione."""
        dopo = self.ultimo_clic(blocco.body)
        return dopo > 0 and any(isinstance(x, ast.Assert) and x.lineno > dopo and codice_di(x.test) == ast.unparse(ast.parse(controllo, mode="eval").body) for x in blocco.body)

    def _controlli_di(self, nome):
        """Tutti i with nav.controllo(...) delle prove con questo nome, con i primi tre argomenti."""
        if nome not in self._controlli:
            self._controlli[nome] = [
                (w, i.context_expr.args[:3]) for f in self.funzioni[nome] for w in self.nodi(f) if isinstance(w, ast.With) for i in w.items
                if isinstance(i.context_expr, ast.Call) and getattr(i.context_expr.func, "attr", "") == "controllo"
                and len(i.context_expr.args) >= 3]
        return self._controlli[nome]

    @staticmethod
    def corrisponde(nodo, testo):
        if isinstance(nodo, ast.Constant):
            return nodo.value == testo
        if isinstance(nodo, ast.JoinedStr):
            forma = "".join(re.escape(v.value) if isinstance(v, ast.Constant) else ".+" for v in nodo.values)
            return regola(forma, re.S).fullmatch(testo) is not None
        return isinstance(nodo, (ast.Name, ast.Attribute, ast.Subscript, ast.IfExp, ast.BinOp, ast.Call))  # valore di un ciclo

    def blocchi(self, riga):
        """I with nav.controllo(pagina, elemento, atteso) da cui puo' nascere la riga."""
        nomi = self._nomi_di(riga["prova"])
        attesi = (riga["pagina"], riga["elemento"], riga["atteso"])
        trovati = [w for n in nomi for w, argomenti in self._controlli_di(n) if all(map(self.corrisponde, argomenti, attesi))]
        return trovati

    def _nomi_di(self, prova):
        """Le funzioni prova_ da cui puo' venire "prova_nome-desktop": il nome intero, seguito da altro che non lo continua."""
        if prova not in self._nomi:
            self._nomi[prova] = [n for n in self.funzioni if n.startswith("prova_") and prova.startswith(n)
                                 and not re.match(r"[A-Za-z0-9_]", prova[len(n):])]
        return self._nomi[prova]

    @staticmethod
    def bersaglio(nodo):
        """(ruolo ARIA, nome, scelto con .first) di get_by_role(...), anche con .first in coda."""
        primo = False
        while isinstance(nodo, (ast.Attribute, ast.Call)):
            if isinstance(nodo, ast.Attribute):
                primo = primo or nodo.attr in ("first", "last", "nth")
                nodo = nodo.value
                continue
            if getattr(nodo.func, "attr", "") == "get_by_role" and nodo.args and isinstance(nodo.args[0], ast.Constant):
                nome = next((k.value for k in nodo.keywords if k.arg == "name"), None)
                if isinstance(nome, ast.Constant) and isinstance(nome.value, str):
                    return nodo.args[0].value, nome.value, primo
                return None
            nodo = nodo.func
        return None

    def servita_dalla_prova(self, blocco):
        """La pagina o la risposta arriva dalla prova e non dall'app: premerla non prova il sito.

        Restano validi i siti esterni finti e le risposte dell'app soltanto inoltrate (response=...).
        """
        if id(blocco) not in self._servite:
            self._servite[id(blocco)] = any(self._serve(f, blocco) for f in self.contenitore.get(id(blocco), ()))
        return self._servite[id(blocco)]

    def _serve(self, funzione, blocco):
        nomi = {x.id for x in self.nodi(blocco) if isinstance(x, ast.Name)}
        tolte = {codice_di(x.args[0]) for x in self.nodi(funzione) if isinstance(x, ast.Call) and getattr(x.func, "attr", "") == "unroute"
                 and x.args and x.lineno < blocco.lineno}  # da qui risponde di nuovo l'app
        for x in self.nodi(funzione):
            if isinstance(x, ast.Call) and getattr(x.func, "attr", "") == "set_content":
                radice = x.func.value
                while isinstance(radice, ast.Attribute):
                    radice = radice.value
                if getattr(radice, "id", None) in nomi or not isinstance(radice, ast.Name):
                    return True
        viste, coda = set(), [funzione]
        while coda:
            f = coda.pop()
            if id(f) in viste:
                continue
            viste.add(id(f))
            coda += [g for a in f.args.args for g in self.funzioni.get(a.arg, [])]  # le fixture chieste per nome
            altrove = self._solo_altri_motori(f)
            for x in self.nodi(f):
                if not isinstance(x, ast.Call) or id(x) in altrove:
                    continue
                coda += self.chiamate(x)
                if f is funzione and x.lineno > blocco.end_lineno:
                    continue
                if getattr(x.func, "attr", "") == "route" and len(x.args) == 2 and codice_di(x.args[0]) not in tolte \
                        and (self._risponde(x.args[1]) or self._risponde_dopo(f)) and not self._esterno(x.args[0]):
                    return True
        return False

    def _solo_altri_motori(self, funzione):
        """I nodi dentro "if MOTORE != 'chromium':": gli esiti che contano arrivano tutti da Chromium, che non ci passa mai."""
        return {id(y) for x in self.nodi(funzione) if isinstance(x, ast.If) and codice_di(x.test) == "MOTORE != 'chromium'" for r in x.body for y in ast.walk(r)}

    def _risponde(self, gestore):
        """Il gestore di una rotta del browser scrive lui la risposta?"""
        corpi = [gestore] if isinstance(gestore, ast.Lambda) else self.funzioni.get(getattr(gestore, "id", "") or getattr(gestore, "attr", ""), [])
        if not corpi:
            return True
        return any(isinstance(x, ast.Call) and getattr(x.func, "attr", "") == "fulfill" and "response" not in {k.arg for k in x.keywords}
                   for c in corpi for x in ast.walk(c))

    @staticmethod
    def _risponde_dopo(funzione):
        """La funzione mette da parte la richiesta e scrive lei la risposta piu' avanti, fuori dal gestore: rotta.fulfill(body=...)."""
        coda = list(funzione.body)
        while coda:
            x = coda.pop()
            if isinstance(x, (ast.FunctionDef, ast.Lambda)):
                continue  # un gestore si giudica con la sua rotta
            if isinstance(x, ast.Call) and getattr(x.func, "attr", "") == "fulfill" and "response" not in {k.arg for k in x.keywords}:
                return True
            coda += ast.iter_child_nodes(x)
        return False

    def _esterno(self, indirizzo, giri=0):
        """L'indirizzo intercettato e' di sicuro quello di un altro sito."""
        testi = [x.value for x in ast.walk(indirizzo) if isinstance(x, ast.Constant) and isinstance(x.value, str)]
        nomi = [x.id for x in ast.walk(indirizzo) if isinstance(x, ast.Name)]
        if "BASE" in nomi or any(t.startswith(("/", "*")) or "127" in t for t in testi):
            return False
        return any(re.match(r"\^?https:", t) for t in testi) or giri < 3 and any(
            self._esterno(v, giri + 1) for n in nomi for v in self.costanti.get(n, []))

    def ultimo_clic(self, corpo):
        """Riga dell'ultimo comando che preme qualcosa, anche con un selettore CSS o tramite funzioni."""
        chiave = tuple(map(id, corpo))
        if chiave in self._clic:
            return self._clic[chiave]

        def preme(f, giri=0):
            if (id(f), giri) not in self._preme:
                self._preme[id(f), giri] = cerca(f, giri)
            return self._preme[id(f), giri]

        def cerca(f, giri):
            return any(isinstance(x, ast.Call) and (getattr(x.func, "attr", "") in ("click", "tap", "press")
                       or giri < 3 and any(preme(g, giri + 1) for g in self.chiamate(x))) for x in self.nodi(f))

        righe = [x.lineno for i in corpo for x in ast.walk(i) if isinstance(x, ast.Call)
                 and (getattr(x.func, "attr", "") in ("click", "tap", "press") or any(map(preme, self.chiamate(x))))]
        self._clic[chiave] = max(righe, default=0)
        return self._clic[chiave]

    def chiede_da_sola(self, nodi, giri=0):
        """La prova, anche tramite un aiuto, manda lei la richiesta o sposta lei la pagina con uno script: allora non e' l'app a farlo."""
        for x in (n for istruzione in nodi for n in ast.walk(istruzione)):
            if isinstance(x, ast.Attribute) and x.attr == "request":
                return True
            if not isinstance(x, ast.Call):
                continue
            if getattr(x.func, "attr", "").startswith(("evaluate", "eval_on")) and any(
                    isinstance(y, ast.Constant) and isinstance(y.value, str) and re.search(r"fetch|submit|location|XMLHttp|sendBeacon|\.click", y.value) for y in ast.walk(x)):
                return True
            if giri < 3 and any(self.chiede_da_sola(f.body, giri + 1) for f in self.chiamate(x)):
                return True
        return False

    SPOSTA = {"goto", "reload", "go_back", "go_forward", "set_content"}

    def _sposta(self, nodo, nomi, giri=0):
        """Righe dei comandi con questi nomi, anche dentro le funzioni di aiuto."""
        righe = []
        for x in ast.walk(nodo):
            if isinstance(x, ast.Call) and (getattr(x.func, "attr", "") in nomi or giri < 3 and any(self._sposta(f, nomi, giri + 1) for f in self.chiamate(x))):
                righe.append(x.lineno)
        return righe

    def dopo_il_clic_non_sposta(self, blocco):
        """Il blocco preme qualcosa, e da li' in poi la pagina cambia solo se la cambia l'app. Prima apre al massimo una pagina."""
        premuto, spostata = self.ultimo_clic(blocco.body), [n for y in blocco.body for n in self._sposta(y, self.SPOSTA)]
        return premuto > 0 and len(spostata) <= 1 and all(n < premuto for n in spostata)

    def partenza(self, blocco):
        """L'indirizzo aperto con goto subito prima del blocco, se da allora la prova non ha premuto altro; "" se non e' certo."""
        for f in self.contenitore.get(id(blocco), ())[:1]:
            for x in self.nodi(f):
                for nome in ("body", "orelse", "finalbody"):
                    fratelli = getattr(x, nome, None)
                    if not isinstance(fratelli, list) or not any(y is blocco for y in fratelli):
                        continue
                    for y in reversed(list(itertools.takewhile(lambda z: z is not blocco, fratelli))):
                        if isinstance(y, ast.Expr) and isinstance(y.value, ast.Call) and getattr(y.value.func, "attr", "") == "goto" and len(y.value.args) == 1:
                            dove = y.value.args[0]
                            testo = dove.value if isinstance(dove, ast.Constant) else self.scritte_li[id(blocco)].get(dove.id, "") if isinstance(dove, ast.Name) else ""
                            return testo.partition("?")[0] if isinstance(testo, str) else ""
                        if self.ultimo_clic([y]) or self._sposta(y, self.SPOSTA) or self.chiede_da_sola([y]):
                            return ""
        return ""

    def chiamate(self, x):
        nome = getattr(x.func, "attr", "") or getattr(x.func, "id", "")
        metodo = isinstance(x.func, ast.Attribute)
        return [f for f in self.funzioni.get(nome, []) if metodo == ([a.arg for a in f.args.args][:1] == ["self"])]

    def premuti(self, corpo, giri=0):
        """[(bersaglio, riga del comando)] premuti nel corpo, anche tramite funzioni di aiuto."""
        esito = []
        for x in (n for istruzione in corpo for n in ast.walk(istruzione)):
            if not isinstance(x, ast.Call):
                continue
            nome = getattr(x.func, "attr", "") or getattr(x.func, "id", "")
            if nome == "click" and isinstance(x.func, ast.Attribute):
                esito.append((self.bersaglio(x.func.value), x.lineno))
                continue
            candidate = self.chiamate(x)  # nav.entra(...) e entra(...) sono funzioni diverse
            if giri < 3 and len(candidate) == 1:
                f = candidate[0]
                esito += [(b, x.lineno) for b, _ in self.premuti(f.body, giri + 1)]
                nomi = [a.arg for a in f.args.args]
                nomi = nomi[1:] if nomi[:1] == ["self"] else nomi
                cliccati = {c.func.value.id for c in self.nodi(f) if isinstance(c, ast.Call) and isinstance(c.func, ast.Attribute)
                            and c.func.attr == "click" and isinstance(c.func.value, ast.Name)}
                esito += [(self.bersaglio(a), x.lineno) for n, a in zip(nomi, x.args) if n in cliccati]
        return sorted(((b, n) for b, n in esito if b), key=lambda x: x[1])

    def controlla(self, corpo, dopo, giri=0):
        """Dopo aver premuto c'e' un controllo diverso dal solo codice 200?"""
        for x in (n for istruzione in corpo for n in ast.walk(istruzione)):
            if getattr(x, "lineno", 0) < dopo:
                continue
            if isinstance(x, ast.Call) and getattr(x.func, "id", "") == "expect":
                return True
            # Una funzione chiamata dopo il clic, che non preme altro e che dentro controlla qualcosa.
            if isinstance(x, ast.Call) and x.lineno > dopo and giri < 3 and self.chiamate(x) and all(
                    self.ultimo_clic(g.body) == 0 and self.controlla(g.body, 0, giri + 1) for g in self.chiamate(x)):
                return True
            if isinstance(x, ast.Assert) and not re.fullmatch(r"\(?.*\.(status|ok)( == 200)?\)?", codice_di(x.test)):
                return True
        return False


ARIA = {"button": ("pulsante", "pulsante di invio"), "link": ("link",)}
PAGINE_DI_ERRORE = "qrfacile_app/error_pages.py"
INTERROTTA = re.compile(r"(Locator|Page|Frame)\.\w+:|Timeout|net::", re.I)


def stessa_pagina(segnata, percorso):
    """Nei risultati un tratto variabile e' scritto "…"."""
    a, b = segnata.split("/"), percorso.split("/")
    return len(a) == len(b) and all((x == "…" and "{" in y) or x == y for x, y in zip(a, b))


class Sito:
    """Cio' che serve per abbinare le righe di un file di risultati: voci, rotte e registro dell'app."""

    def __init__(self, dati, richieste, errori=None, memoria=None):
        self.testi = {} if memoria is None else memoria  # (voce, testo premuto) -> confronto
        self.elementi = [e for e in dati["elementi"] if e["in_uso"] == "si"]
        rotte = [r for r in dati["rotte"] if r["metodo"] != "MOUNT" and not r["coperta_da"]]
        self.percorsi = [(r["metodo"], r["percorso"], compila(r["schema"], None)) for r in rotte]
        self.pagine = {r["percorso"]: r for r in rotte if r["metodo"] == "GET"}
        self.chieste = {next(((m, p) for m, p, r in self.percorsi if m == metodo and r.match(via)), None) for metodo, via in richieste}
        self.con_elementi = {p for e in self.elementi for p in (*e["_pagine"], *e.get("_possibili", ()))}
        self.registro = {(metodo, mascherato(via)) for metodo, via in richieste}
        self.chiusi, self.unici = set(dati.get("_chiusi", ())), set(dati.get("_unici", ()))
        self.effetti, self.dichiarati = dati.get("_effetti", ()), {}  # posizione della riga -> motivo del rimando dichiarato
        self.tipi = dati.get("_tipi", {})  # nome del tipo di contenuto -> funzioni che ne scrivono la pagina pubblica
        self.errori = errori  # None se il registro manca: allora ogni pagina puo' aver mostrato un errore
        self._viste, self._simili, self._presenti = {}, {}, {}

    def testo(self, voce, pulsante):
        chiave = voce["id"], pulsante
        if chiave not in self.testi:
            self.testi[chiave] = confronta_testo(voce, pulsante)
        return self.testi[chiave]

    def presenti(self, vista):
        """Le voci che possono esserci in quella pagina."""
        if vista not in self._presenti:
            pagina = self.pagina(vista)
            self._presenti[vista] = [e for e in self.elementi if self.puo_esserci(e, vista, pagina)]
        return self._presenti[vista]

    def rotte_viste(self, via, metodo=None):
        """Percorsi registrati che rispondono a quello visto dal browser, con qualunque metodo se non e' detto."""
        if (via, metodo) not in self._viste:
            self._viste[via, metodo] = percorsi_osservati(via, [p for m, p, _ in self.percorsi if metodo in (None, m)])
        return self._viste[via, metodo]

    def pagina(self, vista):
        """La sola rotta, o il solo file statico, che mostra la pagina del clic."""
        pagine = {vista} if vista.startswith("/static/") else self.rotte_viste(vista, "GET") or self.rotte_viste(vista)
        if len(pagine) > 1:  # chi serve un file non ha nulla da premere: ".../preview/logo" non e' ".../preview/gallery"
            pagine = pagine & self.con_elementi or pagine
        if len(pagine) != 1:
            raise LookupError("pagina del clic non riconducibile a una sola rotta")
        return next(iter(pagine))

    def simili(self, vista, pulsante):
        """[(voce, CERTO o POSSIBILE)]: le voci che possono essere quel pulsante in quella pagina."""
        if (vista, pulsante) not in self._simili:
            self._simili[vista, pulsante] = [(e, t) for e in self.presenti(vista) if e["tipo"] not in ("modulo", "chiamata JavaScript") and (t := self.testo(e, pulsante))]
        return self._simili[vista, pulsante]

    def tutte(self, vista, pulsante):
        """Come simili(), piu' le voci con un testo che il codice non contiene (il titolo di una scheda, un nome)."""
        return [(e, t) for e in self.presenti(vista) if e["tipo"] not in ("modulo", "chiamata JavaScript")
                and (t := self.testo(e, pulsante) or testo_ignoto(e, pulsante))]

    def ruoli_pagina(self, pagina):
        """(ruoli della pagina, ruoli che il codice ammette in piu'): il TSV prova la risorsa di un altro, il codice accetta anche chi ha la propria."""
        rotta = self.pagine.get(pagina, {})
        return rotta.get("ruoli", SCONOSCIUTO), rotta.get("ruoli_in_piu_nel_codice", [])

    def puo_esserci(self, voce, vista, pagina):
        """Una voce senza pagina nota puo' comparire ovunque, salvo dove si puo' escludere.

        Una con pagine note puo' comparire anche dove arriva una chiamata per interfaccia: li' non si puo' escludere.
        """
        if voce["_pagine"] or voce.get("_solo_possibili"):
            return pagina in voce["_pagine"] or pagina in voce.get("_possibili", ())
        if vista.startswith("/static/"):
            return False
        if voce["file"] == PAGINE_DI_ERRORE:
            # Un indirizzo che accetta solo invii si vede nella barra soltanto quando la risposta e' un errore.
            metodi = {"GET"} if pagina in self.pagine else {"GET", "POST"}
            return self.errori is None or any((m, vista) in self.errori for m in metodi)
        # Quella di un sottopacchetto (i moduli) compare solo nelle pagine servite da quel sottopacchetto.
        casa, rotta = voce["file"].split("/")[:-1][:2], self.pagine.get(pagina)
        return len(casa) < 2 or rotta is None or casa == rotta["file"].split("/")[:-1][:2]


def abbina(dati, risultati, prove, richieste, giro, errori=None, memoria=None):
    """(esiti per ID, non abbinati). Ogni dubbio lascia la voce "da provare"."""
    sha, sito = risultati["commit"], Sito(dati, richieste, errori, memoria)
    esiti, scarti = {}, []

    def segna(v, riga, pulsante, esito="provato"):
        r = esiti.setdefault(v["id"], {"pagina": riga["pagina"], "elemento": v["testo"], "file": v["file"],
                                       "destinazione": f"{v['metodo']} {v['destinazione']}", "ruoli": {}})
        r = r["ruoli"].setdefault(riga["ruolo"], {}).setdefault(sha, {"esito": esito, "sha": sha, "giro": giro, "controlli": []})
        r["esito"] = "fallito" if riga["esito"] != "riuscita" else peggiore(r["esito"], esito)
        motivo = sito.dichiarati.get(id(riga))
        r["controlli"].append({**({"effetto_dichiarato": motivo} if motivo else {}), "prova": riga["prova"], "vista": riga["vista"], "atteso": riga["atteso"], "esito": riga["esito"], "pulsante": pulsante,
                               "ottenuto": " ".join(riga["ottenuto"].split())[:300]})

    for riga in risultati["controlli"]:
        chiamata = chiamata_osservata(riga, sito, prove)
        if chiamata:
            segna(chiamata, riga, "")
        try:
            if riga.get("spento"):
                segna(voce_spenta(riga, sito, prove), riga, riga["spento"]["pulsante"], SPENTO)
                continue
            voce = (_voce_osservata if "premuti" in riga else _voce_premuta)(riga, sito, prove)
            pulsante = _clic_della_prova(riga)["pulsante"] if riga.get("premuti") else riga["elemento"]
        except LookupError as motivo:
            if chiamata:
                continue
            scarti.append({k: riga[k] for k in ("pagina", "elemento", "ruolo", "vista", "prova", "atteso", "esito")} | {"motivo": str(motivo), "sha": sha})
            continue
        # Premere il pulsante e' anche l'unico modo di provare il modulo che lo contiene.
        modulo = modulo_inviato(riga, sito, voce, prove) if riga.get("premuti") else None
        for v in filter(None, (voce, modulo)):
            segna(v, riga, pulsante)
    return esiti, scarti


SPENTO = "spento apposta"


def peggiore(*esiti):
    """L'esito di piu' controlli insieme: uno fallito conta sempre; "spento apposta" vale solo se nessuno l'ha premuto."""
    return next((x for x in ("fallito", "provato", SPENTO) if x in esiti), "")


def chiamata_osservata(riga, sito, prove):
    """La chiamata JavaScript che questo controllo ha fatto partire dalla sua pagina, oppure None.

    Non si preme: si prova l'azione che la fa partire. La prova dichiara quale chiamata guarda ("destinazione") e controlla l'effetto; il
    browser deve aver registrato la richiesta, riuscita, dopo l'apertura della pagina che contiene lo script. Non vale se
    la richiesta la manda la prova, o se porta li' il link o il pulsante premuto. Per una "location" la pagina puo' anche essere quella
    che la prova apre subito prima del controllo, senza premere altro in mezzo.
    """
    if riga["esito"] != "riuscita" or not riga.get("destinazione") or "risposte" not in riga:
        return None
    voci = [e for e in sito.elementi if e["tipo"] == "chiamata JavaScript" and e["destinazione"] == riga["destinazione"] and e["rotta"]]
    blocchi = prove.blocchi(riga) if len(voci) == 1 else []
    if not blocchi or any(map(prove.servita_dalla_prova, blocchi)) or not all(map(prove.con_effetto, blocchi)) or any(prove.chiede_da_sola(b.body) for b in blocchi):
        return None
    voce, naviga = voci[0], voci[0]["testo"] != "fetch"
    metodo, percorso = voce["rotta"].split(" ", 1)

    def arriva(r, m, percorsi, massimo):
        chiesto, _, via = r["richiesta"].partition(" ")
        viste = sito.rotte_viste(via, m) if chiesto == m and r["stato"] < massimo and not RIFIUTATA.match(r["verso"]) else set()
        return len(viste) == 1 and viste <= percorsi

    risposte, pagine = riga["risposte"], set(voce["_pagine"])
    if any(c["destinazione"] == r["richiesta"] for c in riga["premuti"] for r in risposte if arriva(r, metodo, {percorso}, 400)):
        return None
    aperta = max((i for i, r in enumerate(risposte) if arriva(r, "GET", pagine, 300)), default=None)
    if naviga and not all(map(prove.dopo_il_clic_non_sposta, blocchi)):
        return None
    if aperta is None:
        partenze = {prove.partenza(b) for b in blocchi}
        if not naviga or riga["premuti"] or partenze != {riga["pagina"]} or not partenze <= pagine or ("GET", riga["pagina"]) not in sito.registro:
            return None
    dopo = risposte[0 if aperta is None else aperta + 1:]
    if not any(arriva(r, metodo, {percorso}, 400) for r in (dopo[:1] if naviga else dopo)):
        return None
    try:
        return _voce_unica(riga, [voce])
    except LookupError:
        return None


def voce_spenta(riga, sito, prove):
    """La voce di un pulsante che il browser ha visto spento e che il server rifiuta anche se la richiesta parte lo stesso."""
    clic = riga["spento"]
    _prova_valida(riga)
    if riga["esito"] != "riuscita" or riga["premuti"] or clic.get("disabilitato") is not True:
        raise LookupError("il pulsante non e' spento, o la prova non e' riuscita")
    blocchi = prove.blocchi(riga)
    if not blocchi or any(map(prove.servita_dalla_prova, blocchi)):
        raise LookupError("controllo non ritrovato nel codice della prova, o pagina servita dalla prova")
    metodo, _, via = clic["destinazione"].partition(" ")
    voce, _ = _voce_certa(riga, clic, sito, {(metodo, p) for p in sito.rotte_viste(via, metodo)})
    if voce["tipo"] not in ("pulsante", "pulsante di invio") or sito.pagina(clic["pagina"]) not in voce["_pagine"]:
        raise LookupError("pagina della voce non ricavabile dal codice")
    avute = [r["stato"] for r in riga["risposte"] if r["richiesta"] == clic["destinazione"]]
    if not avute or not all(400 <= s < 500 for s in avute):
        raise LookupError("manca il rifiuto del server")
    return _voce_unica(riga, [voce], sito.ruoli_pagina(sito.pagina(clic["pagina"])))


def compatta(testo):
    """Il browser mette spazi fra i blocchi, il codice no: si confronta senza spazi."""
    return re.sub(r"\s+", "", testo)


CERTO, POSSIBILE, IGNOTO, ILLEGGIBILE, NO = "certo", "possibile", "ignoto", "illeggibile", ""
VARIABILE = "\ue010\ue011"
DIN_INTERO = re.compile("\ue010[^\ue011]*\ue011")


@functools.lru_cache(maxsize=None)
def _o_maiuscolo(testo):
    """Regola che accetta anche le lettere rese maiuscole dal foglio di stile, mai il contrario."""
    return "".join(f"[{c}{c.upper()}]" if c.islower() and len(c.upper()) == 1 else re.escape(c) for c in testo)


@functools.lru_cache(maxsize=None)
def forma_numero(parte):
    """Regola per una parte dinamica che e' un numero con decimali fissi, come f"{x:.2f}€".replace(".", ","); ".+" per le altre."""
    try:
        nodo = ast.parse(parte.strip("\ue010\ue011"), mode="eval").body
    except SyntaxError:  # espressione accorciata
        return ".+"
    cambio = None
    if isinstance(nodo, ast.Call) and getattr(nodo.func, "attr", "") == "replace" and len(nodo.args) == 2 and all(isinstance(a, ast.Constant) for a in nodo.args):
        cambio, nodo = [a.value for a in nodo.args], nodo.func.value
    if not isinstance(nodo, ast.JoinedStr) or cambio and cambio[0] != ".":
        return ".+"
    regole = []
    for v in nodo.values:
        if isinstance(v, ast.Constant):
            regole.append(re.escape(compatta(v.value.replace(*cambio) if cambio else v.value)))
            continue
        decimali = re.fullmatch(r"f'\.([1-9])f'", ast.unparse(v.format_spec)) if v.format_spec else None
        if not decimali or v.conversion != -1:
            return ".+"
        regole.append(r"-?\d+" + re.escape(cambio[1] if cambio else ".") + rf"\d{{{decimali[1]}}}")
    return "".join(regole)


def confronta_testo(voce, premuto):
    """CERTO se il testo visto e' quello della voce; POSSIBILE se le parti dinamiche non permettono di escluderlo.

    Il browser annota il nome accessibile: se il codice lo scrive in un attributo dinamico, si confronta con quello.
    """
    if voce.get("_nomi"):
        esiti = {_confronta_testo({**voce, "_nome": n}, premuto) for n in voce["_nomi"]}
        return CERTO if CERTO in esiti else POSSIBILE if POSSIBILE in esiti else NO
    esito = _confronta_testo(voce, premuto)
    # Un aria-label che non si legge finirebbe nella parte dinamica del testo: "Paga · 29€" e "Paga · {prezzo}" si somigliano soltanto.
    return POSSIBILE if esito == CERTO and voce.get("_nome_ignoto") and DIN.search(voce["_nome"] or voce["_testo"]) else esito


def _confronta_testo(voce, premuto):
    atteso, premuto = compatta(voce["_nome"] or voce["_testo"]), compatta(premuto)
    if voce.get("_muto"):  # solo title: per il browser il collegamento non ha testo
        return CERTO if not premuto else NO
    noti = {compatta(k): v for k, v in voce.get("_valori", {}).items()}
    parti = re.split("(\ue010[^\ue011]*\ue011)", atteso)
    ignote = [p for p in parti[1::2] if p not in noti]
    if not ignote:
        forma = "".join("(?:" + "|".join(_o_maiuscolo(compatta(v)) for v in noti[p]) + ")" if i % 2 else _o_maiuscolo(p) for i, p in enumerate(parti))
        return CERTO if regola(forma).fullmatch(premuto) else NO
    fissi = re.split("\ue010[^\ue011]*\ue011", atteso)
    if len(re.findall(r"[^\W\d_]", "".join(fissi))) >= 4 and regola("".join(forma_numero(p) if i % 2 else _o_maiuscolo(p) for i, p in enumerate(parti))).fullmatch(premuto):
        return CERTO
    if any(forma_numero(p) != ".+" for p in parti[1::2]) and not regola(
            "".join(_o_maiuscolo(p) if not i % 2 else ".*" if forma_numero(p) == ".+" else forma_numero(p) for i, p in enumerate(parti))).fullmatch(premuto):
        return NO  # il numero scritto dal codice ha i decimali, quello visto no
    if not regola(".*".join(map(_o_maiuscolo, fissi))).fullmatch(premuto):
        return NO
    scritte = voce.get("_scritte")
    if scritte is None or not premuto:
        return POSSIBILE
    # Testo tutto dinamico: puo' essere quello visto solo se il codice che lo produce contiene quelle parole.
    visto, uno_solo = premuto.casefold(), len(parti) == 3

    def compare(scritta):
        s = scritta.casefold()
        if VARIABILE in s:
            pezzi_ = s.split(VARIABILE)
            return len(re.findall(r"[^\W\d_]", "".join(pezzi_))) >= 3 and re.search(".*".join(map(re.escape, pezzi_)), visto) is not None
        return s == visto if uno_solo else len(s) >= 3 and s in visto

    return POSSIBILE if any(map(compare, scritte)) else NO


def testo_ignoto(voce, premuto):
    """IGNOTO se le parti fisse non escludono il testo visto, ma il codice non dice da dove arriva il resto.

    ILLEGGIBILE se il pulsante puo' avere un aria-label scritto altrove: potrebbe essere lui, ma non lo si puo' mai dire.
    """
    if voce.get("_muto"):
        return NO
    atteso, visto = compatta(voce["_nome"] or voce["_testo"]), compatta(premuto)
    fissi, noti = DIN_INTERO.split(atteso), {compatta(k) for k in voce.get("_valori", {})}
    # Se i valori sono scritti nel codice e nessuno e' quello visto, non e' lui.
    libero = len(fissi) > 1 and visto and not all(p in noti for p in DIN_INTERO.findall(atteso))
    if libero and regola(".*".join(map(_o_maiuscolo, fissi))).fullmatch(visto):
        return IGNOTO
    return ILLEGGIBILE if voce.get("_nome_ignoto") and not voce["_nome"] else NO


def testo_corrisponde(voce, premuto):
    """Testo esatto; se la voce ha parti dinamiche, le parti fisse devono esserci tutte e dire qualcosa."""
    return bool(compatta(premuto)) and confronta_testo(voce, premuto) == CERTO


def mascherato(percorso):
    """Come lo scrivono le prove: "…" al posto di numeri, slug e codici."""
    parti = percorso.split("/")
    return "/".join("…" if re.fullmatch(r"\d+|[\w-]{24,}", p) or p and prima in ("e", "d", "preview") else p
                    for prima, p in zip(["", *parti], parti))


def _percorso_scritto(destinazione):
    """Il percorso della destinazione scritta nel codice: senza query e ancora, e senza {sito} davanti, che il browser non annota."""
    modello = re.split(r"[?#]", DIN.sub(VARIABILE, destinazione.strip()))[0]  # un'espressione puo' contenere "?" o "#"
    return re.sub(f"^{VARIABILE}(?:://{VARIABILE})?(?=/)", "", modello)


def _segue(modello, visto, libero=".*"):
    """Il percorso visto puo' nascere da questo modello? Un tratto scritto nel codice deve coincidere."""
    regole, prima = [], ""
    for tratto in modello.split("/"):
        forma = libero.join(map(re.escape, tratto.split(VARIABILE)))
        fisso = VARIABILE not in tratto
        if fisso and prima != VARIABILE:
            forma = re.escape(mascherato(f"{prima}/{tratto}").split("/")[-1])
        elif tratto and tratto != VARIABILE:
            forma = f"(?:…|{forma})"
        regole.append(forma)
        prima = tratto if fisso else VARIABILE
    return regola("/".join(regole)).fullmatch(visto) is not None


def _dopo_il_percorso(scritta, clic):
    """Dominio, query e ancora visti dal browser possono nascere da questa destinazione? Gli esiti vecchi non li hanno."""
    if "dominio" not in clic:
        return True

    def segue(modello, visto):
        return visto == "…" or re.fullmatch(".*".join(map(re.escape, modello.split(VARIABILE))), visto, re.S) is not None

    intero, con_ancora, ancora = DIN.sub(VARIABILE, scritta.strip()).replace("&amp;", "&").partition("#")
    via, con_query, query = intero.partition("?")
    # Una parte dinamica in fondo puo' contenere anche query e ancora; un indirizzo vuoto tiene la query della pagina.
    libera = VARIABILE in via.split("/")[-1]
    if not (segue(unquote(ancora), unquote(clic["ancora"])) if con_ancora else libera or VARIABILE in query or not clic["ancora"]):
        return False
    vista = [tuple(x) for x in clic["query"]]
    if con_query:
        coppie = parse_qsl(query, keep_blank_values=True)
        fisse = [(k, v) for k, v in coppie if VARIABILE not in k]
        if not all(any(k == a and (segue(v, b) if VARIABILE in v else mascherato(v) == b or v == b) for a, b in vista) for k, v in fisse):
            return False
        if VARIABILE not in query and {k for k, _ in vista} != {k for k, _ in fisse}:
            return False
    elif vista and via and not libera:
        return False
    sito = re.match(r"(?:([a-z][a-z0-9+.-]*):)?//([^/]*)|([a-z][a-z0-9+.-]*):", via, re.I)
    if sito and sito[3]:
        return clic["schema"] == sito[3].lower()
    if sito:
        return VARIABILE in sito[2] or clic["dominio"] == sito[2].lower()
    return via.startswith(VARIABILE) or clic["dominio"] == clic.get("sito", "")


def confronta_destinazione(voce, riga, clic, viste):
    """CERTO, POSSIBILE o NO: la destinazione scritta nel codice contro quella vista dal browser.

    Gli esiti vecchi annotano solo metodo e percorso, senza sito, query e ancora: dove questi contano
    serve anche l'indirizzo completo scritto nel controllo della prova.
    """
    metodo, _, via = clic["destinazione"].partition(" ")
    stato, scritta = voce["stato_destinazione"], voce["_destinazione"]
    if voce.get("_indirizzi") and "ancora" in clic:  # gli indirizzi possibili sono scritti tutti nel codice
        giusto = voce["metodo"] == metodo and any(_dopo_il_percorso(x, clic) and _segue(_percorso_scritto(x), via) for x in voce["_indirizzi"])
        return CERTO if giusto else NO
    if scritta is None:
        if stato == "nessuna destinazione":
            return NO if metodo else CERTO
        return POSSIBILE  # modulo aperto altrove: non si sa dove invia, o se c'e' davvero un modulo
    if not metodo or voce["metodo"] != metodo or not _dopo_il_percorso(scritta, clic):
        return NO
    if scritta.strip().startswith("#"):
        return CERTO if via == clic["pagina"] else NO
    percorso = _percorso_scritto(scritta)
    if percorso == VARIABILE:
        completi = [urlsplit(x) for x in re.findall(r"https?://[^\s»\"']+", riga["atteso"])]
        return CERTO if any(x.netloc not in HOST_INTERNI and clic.get("dominio", x.netloc) == ("" if x.hostname == "127.0.0.1" and "dominio" in clic else x.netloc)
                              and mascherato(x.path or "/") == via for x in completi) else POSSIBILE
    schema = re.match(r"([a-z][a-z0-9+.-]*):(//[^/]*)?", percorso, re.I)
    if schema and schema[1].lower() not in ("http", "https"):
        return CERTO if not via.startswith("/") and _segue(percorso[schema.end(1) + 1:], via) else NO
    if schema and schema[2] and schema[2][2:].lower() not in HOST_INTERNI:
        if not _segue(percorso[schema.end():] or "/", via):
            return NO
        return CERTO if VARIABILE not in schema[2] and ("dominio" in clic or schema[0].lower() in riga["atteso"].lower()) else POSSIBILE
    percorso = percorso[schema.end():] if schema else percorso
    if not percorso:
        percorso = clic["pagina"] if not schema else "/"
        return CERTO if via == percorso else NO
    if not percorso.startswith(("/", VARIABILE)):
        percorso = urljoin(clic["pagina"], percorso)
    if not _segue(percorso, via):
        # "{ritorno}/preview": davanti puo' esserci una pagina dell'app, non solo il sito
        intero = DIN.sub(VARIABILE, scritta.strip()).partition("?")[0].partition("#")[0]
        return POSSIBILE if voce.get("_da_parametro") and intero.startswith(VARIABILE + "/") and _segue(intero, via) else NO
    if voce["rotta"] and {tuple(voce["rotta"].split(" ", 1))} == viste:
        return CERTO
    fisso = len(re.findall(r"[^\W\d_]", percorso.replace(VARIABILE, "")))
    return CERTO if stato in ("compatibile", "dinamica", "file statico") and fisso >= 4 and not percorso.startswith(VARIABILE) else POSSIBILE


def confronta_posto(voce, clic, chiusi):
    """CERTO se tag, id e classi sono proprio quelli scritti; NO se il codice li esclude; POSSIBILE negli altri casi."""
    if not clic.get("posizione") or not voce.get("_posti"):
        return POSSIBILE
    *sopra, qui = clic["posizione"]
    nomi = {x for n in sopra for x in (*n["classi"], n["id"])}

    def uguale(scritto, visto):
        return scritto["tag"] == visto["tag"] and scritto["id"] in (None, "", visto["id"]) and set(scritto["classi"]) <= set(visto["classi"])

    def confronta(posto):
        resto = iter(sopra)
        if not uguale(posto, qui) or not all(any(uguale(n, v) for v in resto) for n in posto["sopra"]):
            return NO
        if nomi & chiusi - {x for n in posto["sopra"] for x in (*n["classi"], n["id"])}:
            return NO  # sta in un contenitore il cui contenuto e' scritto tutto altrove
        return CERTO if posto["intere"] and (posto["id"] or "") == qui["id"] and set(posto["classi"]) == set(qui["classi"]) else POSSIBILE

    esiti = {confronta(p) for p in voce["_posti"]}
    return CERTO if CERTO in esiti else POSSIBILE if POSSIBILE in esiti else NO


def posto_unico(voce, clic, unici):
    """L'elemento premuto ha un id o una classe che nel codice e' scritta una volta sola, proprio in questa voce."""
    if not clic.get("posizione"):
        return False
    qui = clic["posizione"][-1]
    propri = {qui["id"], *qui["classi"]} & unici
    return bool(propri) and all(p["tag"] == qui["tag"] and propri & {p["id"], *p["classi"]} for p in voce["_posti"]) and bool(voce["_posti"])


def riconosciuta(simili, riga, clic, viste, sito):
    """La sola voce della pagina che puo' stare dove il browser ha visto il clic, quando testo o destinazione non sono scritti nel codice.

    Le altre voci devono essere tutte escluse (testo, destinazione o posto diversi) e questa deve corrispondere
    esattamente nel posto: stesso tag, stesse classi, stessi contenitori. Non basta mai il posto da solo: servono anche
    un testo che il codice contiene, o la destinazione certa, o una classe che esiste in un punto solo.
    """
    candidate = [(e, t, d) for e, t in simili if (d := confronta_destinazione(e, riga, clic, viste)) and confronta_posto(e, clic, set())]
    candidate = _per_esito_della_pagina(candidate, riga, clic)
    if len(candidate) > 1:
        candidate = [c for c in candidate if confronta_posto(c[0], clic, sito.chiusi)] or candidate
    if riga.get("destinazione"):  # la prova dice quale variante ha preparato, come in _voce_certa
        candidate = [c for c in candidate if c[0]["destinazione"] == riga["destinazione"]] or candidate
    if len(candidate) > 1 and candidate[0][0]["_tag"] and len({e["_tag"] for e, *_ in candidate}) == 1:
        candidate = _variante(candidate, clic)
    if len(candidate) != 1:
        return None
    voce, testo, destinazione = candidate[0]
    if testo == ILLEGGIBILE:
        return None
    if posto_unico(voce, clic, sito.unici):
        return voce
    if confronta_posto(voce, clic, set()) != CERTO:
        return None
    if testo == CERTO:  # manca solo la destinazione, che il browser ha visto e l'app ha ricevuto
        return voce
    contenitori = any(n["id"] or n["classi"] for p in voce["_posti"] for n in p["sopra"])
    return voce if contenitori and (destinazione == CERTO or testo == POSSIBILE) else None


def inviato_dallo_script(riga, sito, modulo, via, prove):
    """Il modulo senza method, premuto il suo pulsante, l'ha spedito lo script della pagina: il browser ha registrato una sola richiesta
    a quell'indirizzo, riuscita, con il metodo che la rotta accetta e che il modulo da solo non userebbe."""
    avute = [r for r in riga.get("risposte", ()) if r["richiesta"].partition(" ")[2] == via]
    if len(avute) != 1 or avute[0]["stato"] >= 300 or len(riga["premuti"]) != 1 or prove is None:
        return False
    metodo = avute[0]["richiesta"].partition(" ")[0]
    rotte = {(metodo, p) for p in sito.rotte_viste(via, metodo)}
    blocchi = prove.blocchi(riga)
    return metodo != modulo["metodo"] and len(rotte) == 1 and rotte <= sito.chieste and bool(blocchi) and not any(prove.chiede_da_sola(b.body) for b in blocchi)


def modulo_inviato(riga, sito, voce, prove=None):
    """Il modulo inviato dal clic: la voce "modulo" con quella destinazione, in quel posto, in quella pagina. Nel dubbio nessuna."""
    clic = _clic_della_prova(riga)
    metodo, _, via = clic["destinazione"].partition(" ")
    posizione = clic.get("posizione") or []
    dove = max((i for i, n in enumerate(posizione[:-1]) if n["tag"] == "form"), default=None)
    if not metodo or dove is None or voce["tipo"] == "link" or not via.startswith("/"):
        return None
    pagina, viste = sito.pagina(clic["pagina"]), {(metodo, p) for p in sito.rotte_viste(via, metodo)}
    # In un modulo GET il browser aggiunge i campi alla query: conta solo il percorso.
    qui = {**{k: v for k, v in clic.items() if k not in ("dominio", "query", "ancora")}, "posizione": posizione[:dove + 1]}
    candidate = [(e, CERTO, d) for e in sito.presenti(clic["pagina"]) if e["tipo"] == "modulo"
                 and (d := confronta_destinazione(e, riga, qui, viste)) and confronta_posto(e, qui, set())]
    if voce["_modulo"]:  # il codice dice in quale modulo sta il pulsante
        candidate = [c for c in candidate if c[0]["_tag"] == voce["_modulo"]]
    if len(candidate) > 1 and candidate[0][0]["_tag"] and len({e["_tag"] for e, *_ in candidate}) == 1:
        candidate = _variante(candidate, qui)
    if len(candidate) != 1:
        return None
    modulo = candidate[0][0]
    # "{ritorno}/preview": il resto l'ha visto il browser. Basta solo se il posto e' esattamente il suo, dentro un contenitore riconoscibile.
    contenitori = any(n["id"] or n["classi"] for p in modulo["_posti"] for n in p["sopra"])
    if candidate[0][2] != CERTO and not (contenitori and confronta_posto(modulo, qui, set()) == CERTO):
        return None
    if not voce["_modulo"] and confronta_posto(modulo, qui, set()) != CERTO:
        return None
    da_script = modulo["inviato_da_script"] and modulo["stato_destinazione"] == "metodo errato" and voce["_modulo"]
    if not (inviato_dallo_script(riga, sito, modulo, via, prove) if da_script else viste & sito.chieste) or not nella_pagina(modulo, riga, clic, pagina):
        return None
    try:
        return _voce_unica(riga, [modulo], sito.ruoli_pagina(pagina), pagina in modulo["_pagine"])
    except LookupError:
        return None


def nella_pagina(voce, riga, clic, pagina):
    """Il codice dice che la voce sta in questa pagina, o la risposta dell'app dimostra che e' la pagina di errore."""
    if pagina in voce["_pagine"]:
        return True
    if voce["file"] == PAGINE_DI_ERRORE:
        stati = [r["stato"] for r in riga.get("risposte", ()) if r["richiesta"].partition(" ")[2] == clic["pagina"]]
        return bool(stati) and all(s >= 400 for s in stati)
    return pagina in voce.get("_possibili", ())


def altre_classi(voce, clic):
    """Il codice scrive per intero le classi di questa voce, e non sono quelle viste: <a href> accanto a <a class="btn" href>."""
    viste = set(clic["posizione"][-1]["classi"]) if clic.get("posizione") else None
    return viste is not None and bool(voce.get("_posti")) and all(p["intere"] and set(p["classi"]) != viste for p in voce["_posti"])


def _per_posto(candidate, clic, chiusi):
    """Toglie le voci che la posizione esclude; chi resta solo grazie a questo deve corrispondere esattamente."""
    posti = [(c, p) for c in candidate if (p := confronta_posto(c[0], clic, set()))]
    if not posti:
        raise LookupError("la posizione vista dal browser non e' quella di nessuna voce")
    if len(posti) > 1:  # i contenitori chiusi servono solo a scegliere: con replace() il codice puo' aggiungervi qualcosa
        posti = [(c, p) for c, _ in posti if (p := confronta_posto(c[0], clic, chiusi))] or posti
    esatti = [x for x in posti if x[1] == CERTO]
    if len(posti) > 1 == len(esatti):  # una sola sta proprio li': le altre contano se le loro classi non sono tutte note
        posti = [x for x in posti if x[1] == CERTO or not altre_classi(x[0][0], clic)]
    if len(posti) == 1 < len(candidate) and posti[0][1] != CERTO:
        raise LookupError("ambiguo: la posizione non basta a distinguere le voci")
    return [c for c, _ in posti]


# Parole con cui le prove descrivono un rifiuto. Meglio una riga in meno che un'azione data per riuscita.
RIFIUTO = re.compile(r"""
    sbagliat|errat[oaie]\b|incoerent|inesistente|non\ valid|soli\ spazi|\bvuot[oaie]\b|password\ (diverse|corta)|al\ contrario
    |(sessione|invito)\b.{0,12}\ scadut|browser\ (l[oa]\ )?(segnala|ferma|chiede|non)|ferma\ l'invio|chiede\ di\ (nuovo|entrare|accedere)
    |rifiutat|\bnegato\b|^sola\ vista|senza\ permess|^senza\ |\bmanca(nte)?\b|non\ riuscit|^annullat|carta\ rifiutata|PayPal\ fermo
    |(niente|nulla)\ (è\ |di\ |viene\ |resta\ )?(salvat|creat|cambiat|inviat)|non\ (cambia|decide|compra|parte|salva|attiva|spedisce)\ nulla
    |\bnon\ (si\ |lo\ |la\ )?(salva|crea|invia|attiva|pubblica|usa|parte|nasce|decide|approva|collega|manda|modifica|compra|riparte|entra|ripete)\b
    |non\ vale\ due\ volte|(pagina|scheda|finestra)\ (vecchia|rimasta)|QR\ finiti|ne\ resta\ uno\ solo|un\ solo\ credito
    |spiega|\blo\ dice\b|\bdice\ (di|quant|qual|cosa|che)|\bavviso\ e\b|:\ (avviso|errore)|\berrore(:|\ e\b)|\bl'errore\b|dopo\ un\ errore|messaggio\ chiaro
    |portat[oa]\ alla\ richiesta|già\ (usat|registrat)|sconosciut|resta\ chiusa""", re.I | re.X)
RIFIUTATA = re.compile(r"/login\?(.*&)?expired\b|.*\?(.*&)?err\b")


SESSIONE_SCADUTA = re.compile(r"sessione\b.{0,12} scadut", re.I)


def _azione_riuscita(riga, voce, clic, viste):
    """Un controllo riuscito che verifica soltanto un rifiuto non prova l'azione. Uno fallito resta invece un segnale."""
    if riga["esito"] != "riuscita":
        return
    invio = "POST" in (voce["metodo"], clic["destinazione"].partition(" ")[0] if clic else "")
    # Al visitatore un link puo' chiedere di entrare: e' cio' che deve fare. Agli altri vuol dire che non si e' aperto.
    rinvio = invio or riga["ruolo"] != "visitatore"
    if "risposte" in riga and viste:
        via = clic["destinazione"].partition(" ")[2]
        avute = [r for r in riga["risposte"] if r["richiesta"] in {f"{m} {via}" for m, _ in viste}]
        if invio and not avute:  # lo scaricamento di un file non lascia risposte: per un GET non si puo' dire
            raise LookupError("premuto, ma l'app non ha ricevuto la richiesta durante il controllo")
        if avute and not any(r["stato"] < 400 and not (rinvio and RIFIUTATA.match(r["verso"])) for r in avute):
            raise LookupError("la prova verifica un rifiuto, non l'azione riuscita")
    atteso = re.sub(r"(?i)rifiutat\w*", "", riga["atteso"]) if "rifiut" in riga["elemento"].lower() else riga["atteso"]
    if (invio or voce["tipo"] in ("pulsante di invio", "modulo")) and RIFIUTO.search(atteso) or rinvio and SESSIONE_SCADUTA.search(atteso):
        raise LookupError("la prova verifica un rifiuto, non l'azione riuscita")


def percorsi_osservati(osservato, percorsi):
    """Il percorso registrato che risponde a quello visto dal browser: il primo, come fa l'app.

    "…" sta per un numero, uno slug o un tratto fisso lungo almeno 24 caratteri. Se un tratto
    fisso cosi' lungo potrebbe rispondere prima, restano tutti i candidati e non si sceglie.
    """
    possibili, tratti = [], osservato.split("/")
    for percorso in percorsi:
        parti, certo = percorso.split("/"), True
        if len(parti) != len(tratti):
            continue
        for prima, visto, parte in zip(["", *tratti], tratti, parti):
            if "{" in parte:
                if not regola(".+".join(map(re.escape, re.split(r"\{[^}]*\}", parte)))).fullmatch(visto):
                    break
            elif visto == "…" and mascherato(f"{prima}/{parte}").split("/")[-1] == "…":
                certo = False
            elif visto != parte:
                break
        else:
            possibili.append(percorso)
            if certo:
                break
    return set(possibili)


def _clic_della_prova(riga):
    """Il clic a cui si riferisce il controllo, oppure nessuno se non e' certo."""
    unici = {(c["pagina"], c["pulsante"], c["destinazione"], c.get("dominio"), c.get("ancora"), str(c.get("query")),
              "/".join(n["tag"] for n in c.get("posizione", ()))): c for c in riga["premuti"]}
    stesso_testo = [c for c in unici.values() if compatta(c["pulsante"]) == compatta(riga["elemento"])]
    if len(stesso_testo) > 1:  # "Salva e continua" esiste su due pagine: conta quella del controllo
        stesso_testo = [c for c in stesso_testo if c["pagina"] == riga["pagina"]] or stesso_testo
    if len(stesso_testo) == 1:
        return stesso_testo[0]
    if stesso_testo:
        raise LookupError("ambiguo: piu' clic con lo stesso testo")
    in_pagina = [c for c in unici.values() if c["pagina"] == riga["pagina"]]
    if len(in_pagina) == 1:  # il nome scritto nella prova e' una descrizione: vale il pulsante visto dal browser
        return in_pagina[0]
    raise LookupError("nessun clic nella pagina del controllo" if not in_pagina else "ambiguo: piu' clic e nessuno con il testo dichiarato")


def _voce_osservata(riga, sito, prove):
    """Abbina usando cio' che il browser ha visto: pagina, testo del pulsante, metodo e percorso.

    Una voce vale solo se e' l'unica che non si puo' escludere: anche un testo o una destinazione
    dinamici, che forse corrispondono, bastano a lasciare la riga non abbinata.
    """
    if not riga["premuti"]:
        raise LookupError("la prova non preme nulla")
    _prova_valida(riga)
    clic = _clic_della_prova(riga)
    blocchi = prove.blocchi(riga)
    if not blocchi:
        raise LookupError("controllo non ritrovato nel codice della prova")
    if any(map(prove.servita_dalla_prova, blocchi)):
        raise LookupError("pagina o risposta servita dalla prova, non dall'app")
    if not all(map(prove.con_effetto, blocchi)):
        raise LookupError("premuto ma senza un controllo dell'effetto")
    pagina = sito.pagina(clic["pagina"])
    metodo, _, via = clic["destinazione"].partition(" ")
    viste = {(metodo, p) for p in sito.rotte_viste(via, metodo)} if via.startswith("/") else set()
    dal_posto = False
    try:
        voce, viste = _voce_certa(riga, clic, sito, viste)
    except LookupError:
        voce = riconosciuta(sito.tutte(clic["pagina"], clic["pulsante"]), riga, clic, viste, sito)
        if voce is None:
            raise
        dal_posto = True
        if clic != riga["premuti"][-1]:
            raise LookupError("il controllo riguarda un clic successivo") from None
        if voce["rotta"] and tuple(voce["rotta"].split(" ", 1)) in viste:
            viste = {tuple(voce["rotta"].split(" ", 1))}
    interna = dal_posto and "dominio" in clic and not clic["dominio"] and via.startswith("/")
    if metodo and (voce["rotta"] or voce["stato_destinazione"] == "metodo errato" or viste and interna):
        if not viste & sito.chieste:
            raise LookupError("destinazione mai chiesta nel registro dell'app")
    elif metodo:
        if clic != riga["premuti"][-1]:
            raise LookupError("il controllo riguarda un clic successivo")
        # Il registro non mostra ancore e siti esterni: li' basta la pagina di partenza.
        fuori = voce["stato_destinazione"] in ("ancora nella pagina", "esterna") or not interna and DIN.fullmatch((voce["_destinazione"] or "").strip())
        if ("GET", clic["pagina"]) not in sito.registro or not fuori and (metodo, via) not in sito.registro:
            raise LookupError("destinazione mai chiesta nel registro dell'app")
    if not nella_pagina(voce, riga, clic, pagina) and (voce["_pagine"] or not via.startswith(clic["pagina"] + "/")):
        raise LookupError("pagina della voce non ricavabile dal codice")
    voce = _voce_unica(riga, [voce], sito.ruoli_pagina(pagina), pagina in voce["_pagine"] or voce["file"] == PAGINE_DI_ERRORE)
    dichiarato = effetto_dichiarato(riga, voce, clic, sito, prove, blocchi)
    if dichiarato:
        sito.dichiarati[id(riga)] = dichiarato["motivo"].strip()
    else:
        _azione_riuscita(riga, voce, clic, viste if voce["rotta"] or voce["inviato_da_script"] or voce["_destinazione"] is None else ())
    return voce


def effetto_dichiarato(riga, voce, clic, sito, prove, blocchi):
    """La riga di g8_effetti_attesi.tsv che questo controllo dimostra, oppure None: allora un rimando resta un rifiuto.

    Il browser deve aver premuto solo quel pulsante, in quella pagina e con quel ruolo, e aver visto un'unica richiesta che cambia dati:
    la sua, con proprio quel rimando. La prova dev'essere quella nominata e fare, dopo il clic, il controllo scritto nella riga.
    """
    if riga["esito"] != "riuscita" or len(riga["premuti"]) != 1:
        return None
    for r in sito.effetti:
        if (r["id"], r["ruolo"], r["pagina"]) != (voce["id"], riga["ruolo"], sito.pagina(clic["pagina"])) or r["prova"] not in prove._nomi_di(riga["prova"]):
            continue
        invii = [x for x in riga.get("risposte", ()) if not x["richiesta"].startswith("GET ")]
        if [(x["richiesta"], x["stato"], x["verso"]) for x in invii] != [(clic["destinazione"], 303, r["verso"])]:
            continue
        if all(prove.verifica_dopo(b, r["controllo"]) for b in blocchi):
            return r
    return None


def _voce_certa(riga, clic, sito, viste):
    """(voce, rotte viste): l'unica voce con testo e destinazione certi."""
    simili = sito.simili(clic["pagina"], clic["pulsante"])
    metodo, _, via = clic["destinazione"].partition(" ")
    if not any(t == CERTO for _, t in simili):
        raise LookupError("nessuna voce in uso con questa pagina e questo testo")
    candidate = _per_esito_della_pagina([(e, t, d) for e, t in simili if (d := confronta_destinazione(e, riga, clic, viste))], riga, clic)
    if metodo and not viste and not any(d == CERTO for *_, d in candidate):
        # modulo senza method: il browser vede GET, lo script invia col metodo della rotta
        altre = sito.rotte_viste(via)
        inviate = [e["id"] for e, t in simili if t == CERTO and e["stato_destinazione"] == "metodo errato" and e["inviato_da_script"] and e["metodo"] == metodo
                   and len(altre) == 1 and altre <= percorsi_osservati(re.sub(r"\{[^{}]*\}", "1", e["destinazione"].split("?")[0]), altre)]
        candidate = [(e, t, CERTO if e["id"] in inviate else d) for e, t, d in candidate]
        viste = {(m, p) for m, p, _ in sito.percorsi if p in altre} if inviate else viste
    if len(viste) > 1:
        raise LookupError("destinazione vista dal browser compatibile con piu' rotte")
    if not any(t == d == CERTO for _, t, d in candidate):
        raise LookupError("il testo c'e' ma la destinazione vista dal browser e' diversa o non risolta")
    if riga.get("destinazione"):
        candidate = [c for c in candidate if c[0]["destinazione"] == riga["destinazione"]] or candidate
    candidate = _per_posto(candidate, clic, sito.chiusi)
    if candidate[0][0]["_tag"] and len({e["_tag"] for e, *_ in candidate}) == 1:
        candidate = _variante(candidate, clic)
    if len(candidate) > 1:
        candidate = _per_risposta(candidate, riga, clic)
    if len(candidate) > 1:
        candidate = _per_codice_della_risposta(candidate, riga, clic)
    if len(candidate) > 1:
        candidate = _per_tipo_salvato(candidate, riga, clic, sito)
    if len(candidate) > 1:
        raise LookupError(f"ambiguo: {len(candidate)} voci con la stessa pagina e lo stesso testo")
    voce, testo, destinazione = candidate[0]
    if not testo == destinazione == CERTO:
        raise LookupError("ambiguo: l'unica voce possibile ha testo o destinazione dinamici")
    return voce, viste


def _aperta_con_errore(riga, clic):
    """Se la pagina del clic era stata aperta, l'ultima volta prima di premere, con un codice di errore (vero) o no (falso). None: non si sa.

    Nel registro clic e risposte sono due elenchi separati. Se la destinazione e' stata chiesta piu' volte, la richiesta del clic e' una
    qualsiasi di quelle che lasciano posto agli altri clic uguali, prima e dopo: si risponde solo se per tutte vale la stessa apertura.
    """
    risposte, voluta = riga.get("risposte", ()), clic["destinazione"]
    uguali = [c for c in riga["premuti"] if c["destinazione"] == voluta]
    richieste = [i for i, r in enumerate(risposte) if r["richiesta"] == voluta]
    dopo = next((len(uguali) - 1 - n for n, c in enumerate(uguali) if c is clic), 0)
    prima = max(len(uguali) - 1 - dopo, 0)
    if len(richieste) < max(len(uguali), 1):
        richieste.append(len(risposte))  # la richiesta del clic puo' non essere nel registro
    else:
        richieste = richieste[prima:len(richieste) - dopo]
    esiti = set()
    for fine in richieste:
        aperte = [r["stato"] for r in risposte[:fine] if r["richiesta"].partition(" ")[2] == clic["pagina"] and not 300 <= r["stato"] < 400]
        esiti.add(aperte[-1] >= 400 if aperte else None)
    return esiti.pop() if len(esiti) == 1 else None


def _per_esito_della_pagina(candidate, riga, clic):
    """Fra la pagina di un'azione riuscita e quella che ne spiega l'errore sceglie il codice con cui la pagina e' stata aperta nello stesso controllo.

    Lo stesso indirizzo puo' mostrare l'una o l'altra. Se il browser non ha registrato l'apertura non si sceglie: anche un testo certo potrebbe stare nell'altra.
    """
    if {c[0].get("_errore") for c in candidate} != {True, False}:
        return candidate
    if (errore := _aperta_con_errore(riga, clic)) is None:
        raise LookupError("ambiguo: la pagina dell'azione riuscita e quella dell'errore hanno lo stesso pulsante")
    return [c for c in candidate if c[0]["_errore"] is errore]


def _per_codice_della_risposta(candidate, riga, clic):
    """Lo stesso indirizzo mostra l'invito (200) o la spiegazione che il browser non lo ricorda (404): sceglie il codice visto dal browser.

    Serve che di ogni voce si legga con quale codice e' scritta, e che nello stesso controllo, prima del clic, la pagina si sia aperta.
    """
    if {c[0].get("_risposta_di_errore") for c in candidate} != {True, False}:
        return candidate
    errore = _aperta_con_errore(riga, clic)
    return candidate if errore is None else [c for c in candidate if c[0]["_risposta_di_errore"] is errore]


def _per_risposta(candidate, riga, clic):
    """Sceglie fra cio' che lo script scrive quando la richiesta riesce e cio' che scrive quando non riesce, dalle risposte viste dal browser.

    Riuscita: la risposta c'e' ed e' buona, e la pagina non e' stata riaperta dopo. Non riuscita: la pagina si e' aperta durante
    il controllo e poi non e' arrivata nessuna risposta buona. Se il registro non lo dice, restano tutte.
    """
    rami = [c[0].get("_ramo") for c in candidate]
    if not all(rami) or len({r[0] for r in rami}) != 1 or len(rami) != len({r[1] for r in rami}):
        return candidate
    risposte = [(*r["richiesta"].partition(" ")[::2], r["stato"]) for r in riga.get("risposte", ())]
    aperture = [i for i, (metodo, via, _) in enumerate(risposte) if metodo == "GET" and via == clic["pagina"]]
    dopo = risposte[aperture[-1] + 1:] if aperture else risposte
    avute = [stato for metodo, via, stato in dopo if metodo == "GET" and _segue(DIN.sub(VARIABILE, rami[0][0]), via)]
    if avute and all(s < 300 for s in avute):
        riuscita = True
    elif all(s >= 400 for s in avute) and (avute or aperture):
        riuscita = False
    else:
        return candidate
    return [c for c in candidate if c[0]["_ramo"][1] is riuscita]


def _per_tipo_salvato(candidate, riga, clic, sito):
    """Sceglie fra pagine scritte da tipi di contenuto diversi, se lo stesso controllo ha appena salvato quel tipo.

    Servono insieme: un solo invio nel controllo prima di questo clic, riuscito, fatto con il pulsante che porta il nome
    del tipo ("Usa Mini-pagina e salva"), e lo stesso nome scritto dalla prova in cio' che si aspetta.
    """
    if clic != riga["premuti"][-1]:
        return candidate
    invii = [c for c in riga["premuti"][:-1] if c["destinazione"].startswith("POST ")]
    if len(invii) != 1:
        return candidate
    risposte = [r for r in riga.get("risposte", ()) if r["richiesta"] == invii[0]["destinazione"]]
    if len(risposte) != 1 or risposte[0]["stato"] >= 400 or RIFIUTATA.match(risposte[0]["verso"]):
        return candidate
    scritti = [DIN_INTERO.sub(lambda m, n=nome: n if m[0].endswith(".label\ue011") else m[0], e["_testo"])
               for nome in sito.tipi for e in sito.presenti(invii[0]["pagina"]) if ".label\ue011" in e["_testo"] and e["metodo"] == "POST"]
    nomi = {nome for nome in sito.tipi if nome in riga["atteso"] and any(compatta(x) == compatta(invii[0]["pulsante"]) and nome in x for x in scritti)}
    if len(nomi) != 1:
        return candidate
    scritte_da = set(map(tuple, sito.tipi[nomi.pop()]))
    scelte = [c for c in candidate if (c[0]["file"], c[0]["funzione"]) in scritte_da]
    return scelte if len(scelte) == 1 else candidate


def _variante(candidate, clic):
    """Fra le varianti dello stesso tag vale quella scritta per intero, non quella con una parte dinamica."""
    via = clic["destinazione"].partition(" ")[2]
    chiavi = {k for k, _ in clic.get("query", ())}

    def tratti_singoli(voce):
        return _segue(_percorso_scritto(voce["_destinazione"] or ""), via, "[^/]*")

    def stesse_chiavi(voce):
        query = DIN.sub(VARIABILE, voce["_destinazione"] or "").replace("&amp;", "&").partition("#")[0].partition("?")[2]
        return "query" in clic and VARIABILE not in "".join(k for k, _ in parse_qsl(query, keep_blank_values=True)) and {k for k, _ in parse_qsl(query, keep_blank_values=True)} == chiavi

    def parti_dinamiche(voce):  # il sito davanti non conta: dipende dalla configurazione
        return re.sub(f"^{VARIABILE}(?:://{VARIABILE})?(?=/)", "", DIN.sub(VARIABILE, (voce["_destinazione"] or "").strip())).count(VARIABILE)

    def schema_scritto(voce):  # "tel:{numero}" dice piu' di "{indirizzo}"
        return re.match(r"[a-z][a-z0-9+.-]*:", (voce["_destinazione"] or "").strip(), re.I) is not None

    def testo_scritto(voce):  # "{nome} — {spiegazione}" dice piu' di "{nome}"
        return len(compatta(DIN_INTERO.sub("", voce["_nome"] or voce["_testo"])))

    def aggiunge_a_tutte(voce):  # lo stesso inizio delle altre e poi un testo fisso, che il browser ha visto: " — " dopo "{nome}"
        testo, altri = voce["_testo"], [c[0]["_testo"] for c in candidate if c[0] is not voce]
        return not voce["_nome"] and all(testo.startswith(x) and x and compatta(DIN_INTERO.sub("", testo[len(x):])) for x in altri)

    for scritta in (lambda e, t, d: t == d == CERTO, lambda e, t, d: d == CERTO and schema_scritto(e), lambda e, *_: not e["testo_dinamico"], lambda e, *_: not e["dinamica"], lambda e, *_: tratti_singoli(e),
                    lambda e, *_: stesse_chiavi(e), lambda e, *_: parti_dinamiche(e) == min(parti_dinamiche(c[0]) for c in candidate),
                    lambda e, t, _: t == IGNOTO and testo_scritto(e) == max(testo_scritto(c[0]) for c in candidate),
                    lambda e, *_: aggiunge_a_tutte(e)):
        candidate = [c for c in candidate if scritta(*c)] or candidate
    return candidate


def _voce_unica(riga, uguali, ruoli_pagina=(SCONOSCIUTO, ()), pagine_certe=True):
    """Se i ruoli o le pagine della voce non sono certi, valgono quelli della pagina in cui e' stata premuta."""
    if len(uguali) > 1:
        raise LookupError(f"ambiguo: {len(uguali)} voci con la stessa pagina e lo stesso testo")
    della_pagina, in_piu = ruoli_pagina
    ruoli = uguali[0]["ruoli"] if pagine_certe and uguali[0]["ruoli"] != SCONOSCIUTO else della_pagina
    if ruoli == SCONOSCIUTO:
        raise LookupError("ruoli della voce da determinare")
    if riga["ruolo"] not in ruoli and riga["ruolo"] not in in_piu:
        raise LookupError("ruolo non previsto per la voce")
    return uguali[0]


def _prova_valida(riga):
    if riga["esito"] not in ("riuscita", "fallita"):
        raise LookupError("esito non riconosciuto")
    if riga["esito"] == "fallita" and (not riga["ottenuto"] or INTERROTTA.match(riga["ottenuto"])):
        raise LookupError("la prova si e' interrotta prima del controllo")


def _voce_premuta(riga, sito, prove):
    """Risultati del vecchio formato, senza i clic: si ricavano dal codice della prova."""
    _prova_valida(riga)
    blocchi = prove.blocchi(riga)
    if len(blocchi) != 1:
        raise LookupError("controllo non ritrovato nel codice della prova")
    blocco = blocchi[0]
    premuti = [(b, n) for b, n in prove.premuti(blocco.body) if b[1] == riga["elemento"]]
    if not premuti:
        raise LookupError("la prova non preme un elemento con questo nome")
    if not prove.controlla(blocco.body, premuti[-1][1]):
        raise LookupError("premuto ma senza un controllo dell'effetto")
    aria, nome, primo = premuti[-1][0]
    tipi = ARIA.get(aria, ())
    in_pagina = [e for e in sito.elementi if e["tipo"] in tipi and any(stessa_pagina(riga["pagina"], p) for p in e["_pagine"])]
    uguali = [e for e in in_pagina if e["testo"] == nome]
    if riga.get("destinazione"):
        uguali = [e for e in uguali if e["destinazione"] == riga["destinazione"]]
    if not uguali:
        raise LookupError("nessuna voce in uso con questa pagina e questo testo")
    if primo and len([e for e in in_pagina if nome.lower() in e["testo"].lower()]) > 1:
        raise LookupError("ambiguo: la prova preme il primo di piu' elementi con testo simile")
    voce = _voce_unica(riga, uguali)
    if not voce["rotta"]:
        raise LookupError("destinazione della voce non risolta")
    if tuple(voce["rotta"].split(" ", 1)) not in sito.chieste:
        raise LookupError("destinazione mai chiesta nel registro dell'app")
    _azione_riuscita(riga, voce, None, ())
    return voce


def errori_da_log(testo):
    """Le richieste che almeno una volta hanno avuto una risposta di errore, con il percorso come lo scrivono le prove."""
    return {(m[1], mascherato(unquote(m[2].split("?")[0]))) for m in re.finditer(r'"([A-Z]+) (/\S*) HTTP/[\d.]+" [45]\d\d', testo)}


def richieste_da_log(testo):
    return {(m[1], unquote(m[2].split("?")[0])) for m in re.finditer(r'"([A-Z]+) (/\S*) HTTP/[\d.]+"', testo)}


@functools.lru_cache(maxsize=None)
def prove_da_git(radice, sha):
    """Il codice delle prove allo SHA provato, letto da git."""
    if not re.fullmatch(r"[0-9a-f]{40}", sha):
        raise SystemExit(f"commit non valido nei risultati: {sha!r}")

    def git(*argomenti):
        return subprocess.run(["git", "-C", str(radice), *argomenti], capture_output=True, check=True).stdout

    with tarfile.open(fileobj=io.BytesIO(git("archive", "--format=tar", sha, "tests/browser"))) as archivio:
        return Prove({f.name: archivio.extractfile(f).read().decode("utf-8") for f in archivio if f.isfile() and f.name.endswith(".py")})


def leggi_archivio(file):
    vuoto = {"voci": {}, "non_abbinati": {}}
    return {**vuoto, **json.loads(file.read_text(encoding="utf-8"))} if file.is_file() else vuoto


def somma_esiti(totale, esiti):
    """Unisce i file di uno stesso giro: un controllo fallito in un'area non sparisce per un'altra riuscita."""
    for i, voce in esiti.items():
        ruoli = totale.setdefault(i, {**voce, "ruoli": {}})["ruoli"]
        for ruolo, per_sha in voce["ruoli"].items():
            for sha, r in per_sha.items():
                prima = ruoli.setdefault(ruolo, {}).get(sha)
                if prima:
                    r = {**r, "controlli": prima["controlli"] + r["controlli"], "esito": peggiore(prima["esito"], r["esito"])}
                ruoli[ruolo][sha] = r


def unisci_archivio(archivio, esiti, scarti, giro, presenti):
    """Registra un giro. Rileggerlo ne sostituisce gli esiti, ma solo per le voci presenti nella matrice.

    Una voce sparita dal codice non si puo' riabbinare: il suo esito resta conservato.
    """
    for i, voce in archivio["voci"].items():
        if i not in presenti:
            continue
        voce["ruoli"] = {ruolo: rimasti for ruolo, per_sha in voce["ruoli"].items()
                         if (rimasti := {sha: r for sha, r in per_sha.items() if r["giro"] != giro})}
    archivio["voci"] = {i: v for i, v in archivio["voci"].items() if v["ruoli"]}
    for i, voce in esiti.items():
        vecchia = archivio["voci"].setdefault(i, {**voce, "ruoli": {}})
        for ruolo, per_sha in voce["ruoli"].items():
            vecchia["ruoli"].setdefault(ruolo, {}).update(per_sha)
    archivio["non_abbinati"][giro] = scarti


def numero_giro(record):
    return int(re.search(r"/runs/(\d+)", record["giro"])[1])


CODICE_APP = ("qrfacile_app", "static", "templates", "sql", "main.py", "requirements.txt")


def app_identica(radice, sha):
    """Dice se un altro commit ha esattamente gli stessi file dell'app (cambiano solo prove o documenti)."""
    def impronte(commit):
        esito = subprocess.run(["git", "-C", str(radice), "ls-tree", commit, "--", *CODICE_APP], capture_output=True, text=True, check=False)
        return esito.stdout if esito.returncode == 0 else ""

    attuale = impronte(sha) if re.fullmatch(r"[0-9a-f]{40}", sha) else ""
    return lambda altro: bool(attuale) and impronte(altro) == attuale


def applica_esiti(dati, archivio, identica=lambda sha: False):
    """Porta gli esiti nelle voci: "provato" e "fallito" valgono solo per lo SHA della matrice."""
    per_id = {x["id"]: e for e in dati["elementi"] for x in [*e.get("doppioni", []), e]}
    uguali = {sha: sha != dati["sha_codice"] and identica(sha)
              for sha in {s for v in archivio["voci"].values() for p in v["ruoli"].values() for s in p}}
    raccolti = {}
    for i, voce in archivio["voci"].items():
        if i in per_id:  # gli esiti di un doppione passano alla voce che lo rappresenta
            somma_esiti(raccolti, {per_id[i]["id"]: voce})
    for i, voce in raccolti.items():
        e = per_id[i]
        scelti = {ruolo: per_sha.get(dati["sha_codice"]) or max(per_sha.values(), key=numero_giro) for ruolo, per_sha in voce["ruoli"].items()}
        e["esiti_per_ruolo"] = {ruolo: {**{k: r[k] for k in ("esito", "sha", "giro", "controlli")}, "attuale": r["sha"] == dati["sha_codice"],
                                         "app_identica": uguali[r["sha"]]}
                                for ruolo, r in scelti.items()}
        attuali = [r for r in scelti.values() if r["sha"] == dati["sha_codice"]]
        altri = [r for r in scelti.values() if r["sha"] != dati["sha_codice"]]

        def riassunto(gruppo):
            return peggiore(*(r["esito"] for r in gruppo))

        e["esito"], e["esito_altro_sha"] = riassunto(attuali) or ESITO, riassunto(altri)
        e["sha_provato"] = ", ".join(sorted({r["sha"] for r in scelti.values()}))
        e["prova"] = ", ".join(sorted({r["giro"] for r in scelti.values()}))
    separa_irraggiungibili(dati)
    for e in dati["elementi"]:
        e["ruoli_non_previsti"] = ruoli_non_previsti(e)
    usate = [e for e in dati["elementi"] if e["in_uso"] == "si"]
    irraggiungibili = dati["conteggi"]["elementi_irraggiungibili_tolti_da_quelli_in_uso"]
    dati["non_abbinati"] = [{**x, "giro": g} for g, righe in archivio["non_abbinati"].items() for x in righe]
    dati["esiti_senza_voce"] = [{"id": i, **{k: v[k] for k in ("pagina", "elemento", "destinazione")}} for i, v in archivio["voci"].items() if i not in per_id]
    dati["conteggi_esiti"] = {
        "elementi in uso": len(usate),
        "provati sul codice attuale": sum(e["esito"] == "provato" for e in usate),
        "falliti sul codice attuale": sum(e["esito"] == "fallito" for e in usate),
        "da provare sul codice attuale": sum(e["esito"] == ESITO for e in usate),
        "di questi, provati solo su un altro SHA": sum(e["esito"] == ESITO and e["esito_altro_sha"] == "provato" for e in usate),
        "di questi, falliti su un altro SHA": sum(e["esito"] == ESITO and e["esito_altro_sha"] == "fallito" for e in usate),
        "provati su un altro SHA con gli stessi file dell'app": sum(identico(e) == "provato" for e in usate),
        "falliti su un altro SHA con gli stessi file dell'app": sum(identico(e) == "fallito" for e in usate),
        "spenti apposta, non contati fra i provati: il browser li ha visti spenti e il server rifiuta la richiesta": sum(identico(e) == SPENTO for e in usate),
        "coppie voce e ruolo provate con un rimando dichiarato": sum(len(rimandi_dichiarati(e)) for e in usate),
        "elementi doppi uniti a un'altra voce": sum(len(e["doppioni"]) for e in usate),
        "provati per tutti i ruoli previsti": sum(premuta_da_tutti(e) and not e["ruoli_non_previsti"] for e in usate),
        "ruoli previsti da rivedere: premuti con successo anche da un ruolo non previsto": sum(bool(e["ruoli_non_previsti"]) for e in usate),
        "di questi, premuti da tutti i ruoli previsti ma non contati sopra": sum(premuta_da_tutti(e) and bool(e["ruoli_non_previsti"]) for e in usate),
        "elementi irraggiungibili, tolti da quelli in uso": irraggiungibili,
        "elementi non in uso, fuori dal totale": len(dati["elementi"]) - len(usate) - irraggiungibili,
        "rotte, tutte da provare": len(dati["rotte"]),
        "righe non abbinate nell'ultimo giro": len(archivio["non_abbinati"][max(archivio["non_abbinati"], key=lambda g: numero_giro({"giro": g}))])
        if archivio["non_abbinati"] else 0,
        "righe non abbinate in tutti i giri": len(dati["non_abbinati"]),
    }


def ruoli_non_previsti(voce):
    """I ruoli che hanno premuto la voce con successo anche se l'elenco dei ruoli previsti non li ha: quell'elenco e' incompleto.

    Un controllo che dimostra un rifiuto non e' un successo.
    """
    if voce["ruoli"] == SCONOSCIUTO:
        return []
    # Come nell'abbinamento, le parole di rifiuto contano solo per un invio: un link puo' aprire davvero un "modulo vuoto".
    invio = voce["metodo"] == "POST" or voce["tipo"] in ("pulsante di invio", "modulo")
    return [ruolo for ruolo, r in voce["esiti_per_ruolo"].items() if ruolo not in voce["ruoli"] and (r["attuale"] or r["app_identica"]) and r["esito"] == "provato"
            and any(c["esito"] == "riuscita" and not (invio and RIFIUTO.search(c["atteso"])) for c in r["controlli"])]


def premuta_da_tutti(voce):
    """Provata, sul codice attuale, da ogni ruolo previsto."""
    return voce["esito"] == "provato" and set(voce["ruoli"]) <= {r for r, x in voce["esiti_per_ruolo"].items() if x["attuale"]}


def da_rivedere(dati):
    """Le righe delle voci in uso con l'elenco dei ruoli previsti incompleto."""
    return [f"- {e['id']} · {cella(pagina_di(e))} · «{cella(e['testo'])}» · previsti: {elenco(e['ruoli'])} · premuta con successo anche da: {', '.join(e['ruoli_non_previsti'])}"
            for e in dati["elementi"] if e["in_uso"] == "si" and e["ruoli_non_previsti"]]


def identico(voce):
    """Esito delle sole prove fatte con gli stessi file dell'app, attuali o di un altro SHA."""
    return peggiore(*(r["esito"] for r in voce["esiti_per_ruolo"].values() if r["attuale"] or r["app_identica"]))


def solo_varianti(voce, r):
    """Se il testo e' dinamico, l'esito vale solo per i testi premuti davvero."""
    premuti = sorted({c["pulsante"] for c in r["controlli"] if c.get("pulsante")})
    return f" solo per «{'», «'.join(premuti)}»" if voce["testo_dinamico"] and premuti else ""


def varianti_provate(voce):
    """I testi premuti, scritti una volta sola; se non sono gli stessi per tutti, divisi per ruolo."""
    per_testi = defaultdict(list)
    for ruolo, r in voce["esiti_per_ruolo"].items():
        if testo := solo_varianti(voce, r):
            per_testi[testo.removeprefix(" solo per ")].append(ruolo)
    if len(per_testi) < 2 and [*per_testi.values()] in ([], [[*voce["esiti_per_ruolo"]]]):
        return "".join(f"solo per {t}" for t in per_testi)
    return "solo per " + "; ".join(f"{t} ({', '.join(ruoli)})" for t, ruoli in per_testi.items())


def rimandi_dichiarati(voce):
    """{ruolo: motivo} dei ruoli per cui, sul codice attuale, vale soltanto un rimando dichiarato in g8_effetti_attesi.tsv."""
    return {ruolo: r["controlli"][0]["effetto_dichiarato"] for ruolo, r in voce["esiti_per_ruolo"].items()
            if (r["attuale"] or r["app_identica"]) and r["esito"] == "provato" and r["controlli"] and all(c.get("effetto_dichiarato") for c in r["controlli"])}


def esito_md(voce):
    ruoli = voce.get("esiti_per_ruolo")
    if not ruoli:
        return voce["esito"]
    rimandi = rimandi_dichiarati(voce)
    pezzi_ = [f"{r['esito']} ({ruolo}{', con il rimando atteso' if ruolo in rimandi else ''})" + solo_varianti(voce, r) + ("" if r["attuale"] else " su altro SHA, stessi file dell'app" if r["app_identica"] else " su altro SHA") for ruolo, r in ruoli.items()]
    mancano = [r for r in voce["ruoli"] if r not in ruoli] if voce["ruoli"] != SCONOSCIUTO else [f"gli altri ruoli, {SCONOSCIUTO}"]
    testo = "; ".join(pezzi_)
    if voce["esito"] == ESITO:
        testo = f"{ESITO} sul codice attuale; {testo}"
    return testo + (f"; {ESITO} per {', '.join(mancano)}" if mancano and voce["esito"] != ESITO else "")


# --------------------------------------------------------------------------- uscite


def cella(testo):
    testo = " ".join(str(testo).split())
    return testo.replace("\\", "\\\\").replace("|", "\\|").replace("<", "&lt;").replace("`", "'") or "—"


def elenco(valore):
    return ", ".join(valore) if isinstance(valore, list) else valore


def test_breve(nomi):
    return ", ".join(nomi[:3]) + (f" e altri {len(nomi) - 3}" if len(nomi) > 3 else "") if nomi else "nessuno"


def atteso_rotta(r):
    if r["metodo"] == "MOUNT":
        return "serve i file della cartella; 404 se il file manca"
    if r["coperta_da"]:
        return f"mai raggiunta: prima risponde {r['coperta_da']}"
    if r["ruoli"] == SCONOSCIUTO:
        return f"regola di accesso {SCONOSCIUTO} ({r['fonte_ruoli']})"
    if len(r["ruoli"]) == len(RUOLI):
        return "accessibile a tutti; 404 o rifiuto se i dati non sono validi"
    extra = ", ".join(r["ruoli_in_piu_nel_codice"])
    return "risponde ai ruoli indicati; login o rifiuto per gli altri" + (
        f". Da verificare anche {extra}: il controllo di ruolo li ammette, il TSV li esclude sulla risorsa di prova" if extra else "")


def atteso_elemento(e):
    stato = e["stato_destinazione"]
    if stato == "metodo errato" and e["inviato_da_script"]:
        return f"lo script della pagina invia a {e['destinazione']}; senza script parte in {e['metodo']}, che la rotta non accetta"
    if stato in ROTTI:
        return f"DIFETTO PROBABILE ({stato}): {e['metodo']} {e['destinazione']}" + (f"; {e['nota']}" if e["nota"] else "")
    if stato == ALCUNI:
        return f"da verificare: {e['metodo']} {e['destinazione']} non ha rotta, ma l'elemento ne ha altre valide secondo una condizione"
    if e["rotta"]:
        return ("invia a " if e["metodo"] != "GET" else "apre ") + e["rotta"] + (" (corrispondenza con parte dinamica)" if stato == "compatibile" else "")
    if stato in ("dinamica", "relativa", SCONOSCIUTO):
        return f"destinazione non risolvibile dal codice: {e['destinazione'] if e['destinazione'] is not None else e['nota']}"
    if stato == "nessuna destinazione":
        return e["nota"] or stato
    return f"{stato}: {e['destinazione']}"


def pagina_di(e):
    if e["file"] == PAGINE_DI_ERRORE:
        return "qualunque pagina che risponde con un errore"
    if not e["pagine"]:
        return f"{e['file']} (pagina {SCONOSCIUTO})"
    if e["numero_pagine"] > 3:
        return f"{e['pagine'][0]} e altre {e['numero_pagine'] - 1}"
    return ", ".join(e["pagine"])


TESTATA = "| pagina | elemento | ruolo | risultato atteso | esito | SHA provato | prova | test esistente |\n|---|---|---|---|---|---|---|---|"


def riga_md(*celle):
    return "| " + " | ".join(cella(c) for c in celle) + " |"


def in_markdown(dati):
    rotte = {r["id"]: r for r in dati["rotte"]}
    elementi = {e["id"]: e for e in dati["elementi"]}
    r_md = {i: riga_md(r["percorso"], f"{i} · {r['metodo']} · {r['file']}:{r['riga']} {r['funzione']}"
                       + ("" if r["in_openapi"] or r["metodo"] == "MOUNT" else " · nascosta da OpenAPI") + (f" · {r['condizione']}" if r["condizione"] else ""),
                       elenco(r["ruoli"]), atteso_rotta(r), r["esito"], r["sha_provato"], r["prova"], test_breve(r["test_esistente"])) for i, r in rotte.items()}
    e_md = {i: riga_md(pagina_di(e), f"{i} · {e['tipo']} «{e['testo'] or 'senza testo'}» · {e['file']}:{e['riga']}"
                       + (f" (+{len(e['doppioni'])} uguali)" if e["doppioni"] else ""),
                       elenco(e["ruoli"]), atteso_elemento(e) + ("" if e["in_uso"] == "si" else f" · NON IN USO ({e['in_uso'][4:]}{'; ' + e['prova_non_uso'] if e.get('prova_non_uso') else ''})"),
                       esito_md(e), e["sha_provato"], e["prova"], test_breve(e["test_esistente"])) for i, e in elementi.items()}
    fuori = ["# Matrice di certificazione: rotte, link, pulsanti e moduli", "",
             f"Generata da `scripts/build_button_matrix.py` sul codice `{dati['sha_codice'] or 'non versionato'}`. Non modificare a mano i numeri.", "",
             "Ogni esito nasce \"da provare\" e cambia solo se una prova nel browser ha premuto l'elemento e controllato l'effetto, ruolo per ruolo.",
             "Un esito ottenuto su un altro SHA resta indicato come tale e non vale per il codice attuale. \"test esistente\" dice solo che un test nomina la rotta.",
             "Il ruolo di un elemento e' l'unione dei ruoli delle pagine che lo contengono: una condizione nel codice puo' restringerlo.",
             "Le voci con stessa pagina, testo e destinazione sono unite: le altre posizioni sono nel JSON, sotto \"doppioni\".",
             "Un link dato per rotto e' un sospetto da verificare, non un difetto accertato.", "",
             "## Conteggi", "", "| voce | numero |", "|---|---|"]
    fuori += [f"| {k.replace('_', ' ')} | {n} |" for k, n in dati["conteggi"].items()]
    if "conteggi_esiti" in dati:
        fuori += ["", "## Esiti", "", "| voce | numero |", "|---|---|"]
        fuori += [f"| {k} | {n} |" for k, n in dati["conteggi_esiti"].items()]
        rivedere = da_rivedere(dati)
        fuori += ["", f"### Ruoli previsti da rivedere ({len(rivedere)})", "",
                  "Un ruolo non previsto le ha premute con successo: l'elenco dei ruoli e' incompleto e non contano fra le provate per tutti i ruoli.", "", *rivedere]
        fuori += ["", f"### Risultati non abbinati ({len(dati['non_abbinati'])})", ""]
        gruppi = Counter((x["pagina"], x["elemento"], x["ruolo"], x["motivo"], x["esito"], x["giro"]) for x in dati["non_abbinati"])
        fuori += [f"- {cella(p)} · «{cella(e)}» · {r} · {esito}, {n} righe · {cella(m)} · {g}" for (p, e, r, m, esito, g), n in gruppi.items()]
        fuori += ["", f"### Esiti conservati di voci non piu' presenti ({len(dati['esiti_senza_voce'])})", ""]
        fuori += [f"- {x['id']} · {cella(x['pagina'])} · «{cella(x['elemento'])}» · {cella(x['destinazione'])}" for x in dati["esiti_senza_voce"]]
    fuori += ["", "## Controlli incrociati", ""]
    for nome, ids in dati["controlli"].items():
        fuori += [f"### {nome.replace('_', ' ')} ({len(ids)})", ""]
        for i in ids:
            if i in elementi:
                e = elementi[i]
                extra = f" · server: {e['csrf_server'] or SCONOSCIUTO}" if nome.startswith("moduli_post") else ""
                if nome == "link_verso_rotte_con_opzione":
                    extra = f" · {cella(rotte[e['rotta_id']]['condizione'])}"
                fuori.append(f"- {i} · {cella(e['file'])}:{e['riga']} · «{cella(e['testo'])}» → {e['metodo']} {cella(e['destinazione'])} ({e['stato_destinazione']}){extra}")
                continue
            r, extra = rotte[i], ""
            if nome == "get_che_modificano_dati":
                extra = " · " + "; ".join(cella(f"{s['operazione']} in {s['dove']} via {' > '.join(s['catena'])}") for s in r["scritture"][:3])
                extra += f" (e altre {len(r['scritture']) - 3})" if len(r["scritture"]) > 3 else ""
            elif nome == "rotte_senza_link" and r["citata_altrove"]:
                extra = " · citata in " + ", ".join(r["citata_altrove"][:3])
            elif nome == "ruoli_da_verificare_oltre_il_tsv":
                extra = f" · TSV: {elenco(r['ruoli'])} · in piu' nel codice: {elenco(r['ruoli_in_piu_nel_codice'])}"
            elif nome == "rotte_coperte":
                extra = " · risponde prima " + cella(r["coperta_da"])
            fuori.append(f"- {i} · {r['metodo']} {cella(r['percorso'])} · {cella(r['file'])}:{r['riga']}{extra}")
        fuori.append("")
    if dati["frammenti_non_letti"]:
        fuori += [f"### frammenti non letti ({len(dati['frammenti_non_letti'])})", ""]
        fuori += [f"- {f['file']}:{f['riga']} · {f['motivo']}" for f in dati["frammenti_non_letti"]] + [""]
    fuori += [f"- Avviso: {a}" for a in dati["avvisi"]]
    fuori += [f"## Rotte ({len(r_md)})", "", TESTATA, *r_md.values(), ""]
    for titolo, scelti in (("Elementi in uso", [e for e in dati["elementi"] if e["in_uso"] == "si"]),
                           ("Elementi irraggiungibili, tolti da quelli in uso", [e for e in dati["elementi"] if e["in_uso"] == IRRAGGIUNGIBILE]),
                           ("Elementi non in uso", [e for e in dati["elementi"] if e["in_uso"] not in ("si", IRRAGGIUNGIBILE)])):
        fuori += [f"## {titolo} ({len(scelti)})", ""]
        per_file = defaultdict(list)
        for e in scelti:
            per_file[e["file"]].append(e["id"])
        for file, ids in per_file.items():
            fuori += [f"### {file} ({len(ids)})", "", TESTATA, *(e_md[i] for i in ids), ""]
    return "\n".join(fuori).rstrip() + "\n"


AREE = (  # in ordine di importanza per una cantina; vale la prima regola che corrisponde
    ("Accesso e registrazione", r"/(login|logout|register-winery|forgot-password|reset-password|verify-email.*|api/me/email.*)$|/verify-email/"),
    ("Dal menu al vino pubblicato", r"/app/(start|dashboard|new-wine|new-label|wine/\{\w+\}($|/(compliance|images|review|publish|unpublish|complete|request)))"),
    ("Export, QR e tipografia", r"/app/(wine/\{\w+\}/(export|stampa|retro)|export|print|wine-formats|labels|bulk)"),
    ("Pagina pubblica per chi scansiona", r"/(e|01|segnala|uploads|preview)/|/demo/public-label"),
    ("Etichette, inviti e collaboratori", r"/app/(label|invit|winery|settings|set-winery|clear-winery|wine/|billing-profile$)"),
    ("Crediti e pagamenti", r"/app/(billing|piani)|/paypal|/pricing"),
    ("Studio grafico", r"/studio|/register-studio"),
    ("QR Link e altri moduli", r"/app/(link|external|new-external|menu|quiz|events|warehouse|business-cards|marketing|modules)|/register-business|/[adcmqr]/"),
    ("Grafiche AI", r"/app/ai|/ai-|/prova-ai"),
    ("Amministrazione", r"/admin"),
    ("Sito pubblico, guide e note legali", r"/"),
)
ORDINE_RUOLI = ("cantina", "visitatore", "studio", "collaboratore", "business", "admin")
BLOCCO = 40


def area_di(voce):
    """Ogni voce sta in un'area sola: quella delle sue pagine, oppure "comuni" se compare ovunque."""
    aree = {next(i for i, (_, regola) in enumerate(AREE) if re.match(regola, p)) for p in voce["_pagine"] or voce.get("_possibili", ())}
    if not aree:
        return len(AREE) + 1
    return aree.pop() if len(aree) == 1 else len(AREE)


def in_da_provare(dati):
    """Le voci in uso ancora da provare, una volta sola, divise in blocchi assegnabili."""
    nomi = [n for n, _ in AREE] + ["Elementi comuni a piu' aree (menu, testata, piede di pagina)", "Pagina non ricavabile dal codice"]
    usate = [e for e in dati["elementi"] if e["in_uso"] == "si"]
    rotte = {r["id"]: r for r in dati["rotte"]}
    fatte = [e for e in usate if identico(e) == "provato"]
    fallite = [e for e in usate if identico(e) == "fallito"]
    irraggiungibili = [e for e in dati["elementi"] if e["in_uso"] == IRRAGGIUNGIBILE]
    spente = [e for e in usate if identico(e) == SPENTO]
    chiuse = {e["id"] for e in fatte + fallite + spente}
    aperte = [e for e in usate if e["id"] not in chiuse]
    # Il modulo si prova premendo il suo pulsante: si elenca con lui, non come lavoro a parte.
    pulsanti = defaultdict(list)
    for e in usate:
        if e["tipo"] == "pulsante di invio" and e["destinazione"] is not None:
            pulsanti[e["file"], tuple(e["_pagine"]), e["metodo"], e["destinazione"]].append(e)
    con_pulsante = {e["id"] for e in aperte if e["tipo"] == "modulo" and pulsanti.get((e["file"], tuple(e["_pagine"]), e["metodo"], e["destinazione"]))}
    lavoro = [e for e in aperte if e["id"] not in con_pulsante]
    gruppi = defaultdict(list)
    for e in lavoro:
        ruoli = [r for r in ORDINE_RUOLI if r in e["ruoli"]] if e["ruoli"] != SCONOSCIUTO else []
        ruolo = "visitatore" if len(ruoli) == len(RUOLI) else ruoli[0] if ruoli else SCONOSCIUTO
        gruppi[area_di(e), (*ORDINE_RUOLI, SCONOSCIUTO).index(ruolo), ruolo].append((e, [r for r in ruoli if r != ruolo]))
    peso = {"pulsante di invio": 0, "modulo": 1, "pulsante": 2, "link": 3}
    fuori = ["# Voci ancora da provare", "",
             f"Generato da `scripts/build_button_matrix.py` sul codice `{dati['sha_codice']}`. Gli ID sono quelli di MATRICE.md.", "",
             "Ogni voce compare una volta, nel ruolo piu' importante che la usa; \"poi\" elenca gli altri ruoli da provare dopo.",
             f"I blocchi hanno al massimo {BLOCCO} voci e si possono assegnare ad agenti diversi. Dentro ogni blocco vengono prima i pulsanti che inviano dati.",
             "Una voce si chiude solo se la prova preme l'elemento, controlla l'effetto e registra pagina, pulsante, destinazione e ruolo.",
             "Attenzione: pagamenti solo simulati e finto SMTP per ogni invio di email.", "",
             "| voce | numero |", "|---|---|", f"| elementi in uso | {len(usate)} |",
             f"| provati con gli stessi file dell'app, per almeno un ruolo | {len(fatte)} |",
             f"| falliti con gli stessi file dell'app, da riprovare dopo la correzione | {len(fallite)} |",
             f"| moduli da provare insieme al loro pulsante, non elencati | {len(con_pulsante)} |",
             f"| voci da provare elencate qui sotto | {len(lavoro)} |",
             f"| voci irraggiungibili, tolte dagli elementi in uso (elenco in fondo) | {len(irraggiungibili)} |",
             f"| voci provate con i ruoli previsti da rivedere (elenco in fondo) | {len(da_rivedere(dati))} |",
             f"| voci spente apposta: in uso, non contate fra le provate (elenco in fondo) | {len(spente)} |", "", "## Prima di tutto: voci fallite da riprovare", ""]
    for e in fallite:
        errori = sorted({c["ottenuto"][:140] for r in e["esiti_per_ruolo"].values() for c in r["controlli"] if c["esito"] == "fallita"})
        fuori.append(f"- {e['id']} · {cella(pagina_di(e))} · «{cella(e['testo'])}» · {cella(' / '.join(errori))}")
    indice, corpo = [], []
    for (area, _, ruolo), voci in sorted(gruppi.items(), key=lambda x: x[0][:2]):
        voci.sort(key=lambda x: (peso.get(x[0]["tipo"], 4), x[0]["_pagine"][:1], x[0]["file"], x[0]["riga"]))
        for n in range(0, len(voci), BLOCCO):
            parte, nome = voci[n:n + BLOCCO], f"{area + 1:02d}-{ruolo.replace(' ', '-')}-{n // BLOCCO + 1}"
            indice.append(f"| {nome} | {nomi[area]} | {ruolo} | {len(parte)} |")
            corpo += ["", f"### {nome} · {nomi[area]} · {ruolo} ({len(parte)})", "",
                      "| ID | pagina | elemento | effetto da controllare | poi | nota |", "|---|---|---|---|---|---|"]
            for e, altri in parte:
                note = [e["nota"]] if e["nota"] else []
                condizione = rotte[e["rotta_id"]]["condizione"] if e["rotta_id"] else ""
                note += [condizione] if condizione else []
                if e["esito_altro_sha"]:
                    note.append(f"{e['esito_altro_sha']} su codice precedente")
                corpo.append(riga_md(e["id"], pagina_di(e), f"{e['tipo']} «{e['testo'] or 'senza testo'}» · {e['file']}:{e['riga']}",
                                     atteso_elemento(e), ", ".join(altri), "; ".join(note)))
    fuori += ["", "## Blocchi", "", "| blocco | area | ruolo | voci |", "|---|---|---|---|", *indice, "", "## Elenco", *corpo]
    fuori += ["", "## Voci provate: ruoli e varianti ancora da coprire", ""]
    for e in fatte:
        mancano = ([r for r in ORDINE_RUOLI if r in e["ruoli"] and r not in e["esiti_per_ruolo"]] if e["ruoli"] != SCONOSCIUTO
                   else [f"gli altri ruoli, {SCONOSCIUTO}"])
        varianti = varianti_provate(e)
        if mancano or varianti:
            fuori.append(f"- {e['id']} · {cella(pagina_di(e))} · «{cella(e['testo'])}» · mancano: {', '.join(mancano) or 'nessun ruolo'}"
                         + (f" · provata {cella(varianti)}" if varianti else ""))
    fuori += ["", f"## Ruoli previsti da rivedere ({len(da_rivedere(dati))})", "",
              "Un ruolo non previsto le ha premute con successo: non contano fra le provate per tutti i ruoli.", "", *da_rivedere(dati)]
    rimandi = [(e, rimandi_dichiarati(e)) for e in usate if rimandi_dichiarati(e)]
    fuori += ["", f"## Ruoli provati con un rimando atteso ({sum(len(x) for _, x in rimandi)})", "",
              f"Per questi ruoli il server deve rimandare altrove: la prova ha premuto e ha visto proprio quel rimando. Le righe sono in tests/{FILE_EFFETTI}.", ""]
    fuori += [f"- {e['id']} · {cella(pagina_di(e))} · «{cella(e['testo'])}» · {ruolo}: {cella(motivo)}" for e, x in rimandi for ruolo, motivo in x.items()]
    fuori += ["", f"## Voci spente apposta ({len(spente)})", "",
              "Restano fra gli elementi in uso ma non contano come provate: una prova ha visto nel browser il pulsante spento e il server rifiutare la stessa richiesta.", ""]
    for e in spente:
        ruoli = [r for r in ORDINE_RUOLI if e["esiti_per_ruolo"].get(r, {}).get("esito") == SPENTO]
        mancano = [r for r in ORDINE_RUOLI if r in e["ruoli"] and r not in ruoli]
        fuori.append(f"- {e['id']} · {cella(pagina_di(e))} · «{cella(e['testo'])}» · visto spento da: {', '.join(ruoli)} · mancano: {', '.join(mancano) or 'nessun ruolo'}")
    fuori += ["", f"## Voci irraggiungibili, tolte dagli elementi in uso ({len(irraggiungibili)})", "",
              "Nessuna prova le ha premute e non contano come provate. Il test indicato fallisce se una di loro diventa visibile.", ""]
    fuori += [f"- {e['id']} · {cella(e['file'])}:{e['riga']} · «{cella(e['testo'])}» → {cella(e['destinazione'])} · {cella(e['prova_non_uso'])}" for e in irraggiungibili]
    return "\n".join(fuori) + "\n"


def scrivi(dati, uscita: Path):
    base = uscita.with_suffix("") if uscita.suffix.lower() in (".md", ".json") else uscita
    base.parent.mkdir(parents=True, exist_ok=True)
    json_, md = base.with_name(base.name + ".json"), base.with_name(base.name + ".md")
    if "conteggi_esiti" in dati:
        base.with_name("DA_PROVARE.md").write_text(in_da_provare(dati), encoding="utf-8", newline="\n")
    dati = {**{k: v for k, v in dati.items() if not k.startswith("_")}, "elementi": [{k: v for k, v in e.items() if not k.startswith("_")} for e in dati["elementi"]]}
    json_.write_text(json.dumps(dati, ensure_ascii=False, indent=1) + "\n", encoding="utf-8", newline="\n")
    md.write_text(in_markdown(dati), encoding="utf-8", newline="\n")
    return json_, md


def sha_codice(radice):
    def git(*argomenti):
        return subprocess.run(["git", "-C", str(radice), *argomenti], capture_output=True, text=True, check=False).stdout.strip()

    sporco = git("status", "--porcelain", "--", "qrfacile_app", "templates", "static", "tests")
    return git("rev-parse", "HEAD") + (" con modifiche locali" if sporco else "")


MOTORE = "chromium"


def di_un_altro_motore(file, letti):
    """La matrice conta solo Chromium: Firefox e WebKit ripetono prove gia' contate, e con regole loro.

    Vale cio' che gli esiti dichiarano; se tacciono (i giri vecchi, tutti con Chromium) decidono il nome del file e della cartella scaricata.
    """
    if "motore" in letti:
        return letti["motore"] != MOTORE
    return file.name != "results.json" and file.stem != f"results-{MOTORE}" and file.name.startswith("results-") \
        or re.match(rf"motore-(?!{MOTORE}(-|$))", file.parent.name) is not None


def main(argomenti=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("uscita", type=Path, help="percorso di uscita: vengono scritti .json e .md")
    parser.add_argument("--radice", type=Path, default=Path(__file__).resolve().parents[1])
    parser.add_argument("--esiti", type=Path, nargs="+", default=[], help="results.json, o cartelle che li contengono, con app.log accanto")
    parser.add_argument("--giro", help="indirizzo del giro di GitHub Actions da cui arrivano gli esiti")
    a = parser.parse_args(argomenti)
    if a.esiti and not re.fullmatch(r"https://github\.com/[\w.-]+/[\w.-]+/actions/runs/\d+", a.giro or ""):
        parser.error("con --esiti serve --giro https://github.com/PROPRIETARIO/REPO/actions/runs/NUMERO")
    radice, uscita = a.radice.resolve(), a.uscita.resolve()
    progetto = Progetto.da_cartella(radice, "qrfacile_app")
    rotte, avvisi = carica_rotte(radice, progetto)
    dati = costruisci(radice, progetto, rotte, avvisi, sha_codice(radice))
    archivio_file = uscita.parent / "ESITI.json"
    archivio, scarti, del_giro, memoria = leggi_archivio(archivio_file), [], {}, {}
    # Una cartella dentro l'altra, o scritta due volte, non conta due volte gli stessi file.
    risultati = list(dict.fromkeys(f.resolve() for p in a.esiti for f in (sorted(p.rglob("results.json")) if p.is_dir() else [p])))
    risultati = [(f, letti) for f in risultati if not di_un_altro_motore(f, letti := json.loads(f.read_text(encoding="utf-8")))]
    if a.esiti and not risultati:
        parser.error("nessun results.json trovato fra le prove con Chromium")
    for file, letti in risultati:
        log = file.with_name("app.log")
        registro = log.read_text(encoding="utf-8", errors="replace") if log.is_file() else ""
        esiti, persi = abbina(dati, letti, prove_da_git(radice, letti["commit"]), richieste_da_log(registro), a.giro,
                              errori_da_log(registro) if registro else None, memoria)
        scarti += persi
        somma_esiti(del_giro, esiti)
    if risultati:
        presenti = {x["id"] for e in dati["elementi"] for x in [e, *e["doppioni"]]}
        unisci_archivio(archivio, del_giro, scarti, a.giro, presenti)
        archivio_file.write_text(json.dumps(archivio, ensure_ascii=False, indent=1) + "\n", encoding="utf-8", newline="\n")
    applica_esiti(dati, archivio, app_identica(radice, dati["sha_codice"]))
    for file in scrivi(dati, uscita):
        print(file)
    for nome, numero in dati["conteggi"].items():
        print(f"{nome}: {numero}")
    for nome, numero in dati["conteggi_esiti"].items():
        print(f"{nome}: {numero}")


if __name__ == "__main__":
    # Milioni di oggetti che restano tutti in uso fino alla fine: cercarne di abbandonati costa e non libera nulla.
    gc.disable()
    main()
