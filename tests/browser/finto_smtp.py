"""Server SMTP locale che conserva i messaggi e non li inoltra a nessuno."""
from __future__ import annotations

import base64
import re
import socketserver
import ssl
import threading
import time
from email import message_from_bytes, policy


class _Sessione(socketserver.StreamRequestHandler):
    def _di(self, testo: str) -> None:
        self.wfile.write(testo.encode("ascii") + b"\r\n")
        self.wfile.flush()

    def _riga(self) -> str:
        dati = self.rfile.readline(65536)
        if not dati:
            raise ConnectionError
        return dati.decode("utf-8", "replace").rstrip("\r\n")

    def handle(self) -> None:
        cifrata = autenticata = False
        destinatari: list[str] = []
        self._di("220 finto-smtp")
        try:
            while True:
                riga = self._riga()
                comando = riga.upper()
                if comando.startswith(("EHLO", "HELO")):
                    self._di("250-finto-smtp")
                    self._di("250 AUTH PLAIN" if cifrata else "250 STARTTLS")
                elif comando == "STARTTLS":
                    self._di("220 pronto")
                    self.request = self.server.tls.wrap_socket(self.request, server_side=True)
                    self.rfile = self.request.makefile("rb")
                    self.wfile = self.request.makefile("wb")
                    cifrata = True
                elif comando.startswith("AUTH PLAIN") and cifrata:
                    parti = base64.b64decode(riga.split()[-1]).decode().split("\0")
                    autenticata = tuple(parti[1:]) == self.server.credenziali
                    self._di("235 ok" if autenticata else "535 credenziali errate")
                elif comando.startswith("MAIL FROM") and autenticata:
                    destinatari = []
                    self._di("250 ok")
                elif comando.startswith("RCPT TO") and autenticata:
                    indirizzo = re.search(r"<([^>]*)>", riga).group(1).lower()
                    if indirizzo.startswith("rifiutato-"):
                        self._di("550 casella inesistente")
                        continue
                    destinatari.append(indirizzo)
                    self._di("250 ok")
                elif comando == "DATA" and destinatari:
                    self._di("354 invia")
                    corpo = bytearray()
                    while (pezzo := self.rfile.readline()) not in (b".\r\n", b""):
                        corpo += pezzo[1:] if pezzo.startswith(b"..") else pezzo
                    messaggio = message_from_bytes(bytes(corpo), policy=policy.default)
                    with self.server.blocco:
                        self.server.messaggi.append((list(destinatari), messaggio))
                    self._di("250 conservato")
                elif comando == "RSET":
                    self._di("250 ok")
                elif comando == "QUIT":
                    self._di("221 ciao")
                    return
                else:
                    self._di("503 comando non ammesso")
        except (ConnectionError, ssl.SSLError, OSError):
            return


class FintoSmtp(socketserver.ThreadingTCPServer):
    allow_reuse_address = True
    daemon_threads = True

    def __init__(self, certificato: str, chiave: str, credenziali: tuple[str, str]):
        super().__init__(("127.0.0.1", 0), _Sessione)
        self.tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        self.tls.load_cert_chain(certificato, chiave)
        self.credenziali = credenziali
        self.messaggi: list = []
        self.blocco = threading.Lock()
        threading.Thread(target=self.serve_forever, daemon=True).start()

    @property
    def porta(self) -> int:
        return self.server_address[1]

    def per(self, indirizzo: str) -> list:
        with self.blocco:
            return [m for destinatari, m in self.messaggi if indirizzo.lower() in destinatari]

    def attendi(self, indirizzo: str, quanti: int = 1, secondi: float = 10) -> list:
        scadenza = time.monotonic() + secondi
        while time.monotonic() < scadenza:
            trovati = self.per(indirizzo)
            if len(trovati) >= quanti:
                return trovati
            time.sleep(0.1)
        raise AssertionError(f"Attesi {quanti} messaggi per {indirizzo}, arrivati {len(self.per(indirizzo))}")
