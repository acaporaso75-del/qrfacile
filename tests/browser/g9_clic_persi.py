"""TEMPORANEO: due schede nella stessa finestra di Firefox. Quanti clic si perdono e in quale scheda finiscono."""
import collections
import http.server
import json
import sys
import threading
import time

from playwright.sync_api import Error, sync_playwright

variante, secondi = sys.argv[1], float(sys.argv[2])
PAGINA = b"""<!doctype html><title>x</title><link rel=icon href='data:,'><script>
window.ev=[];for(const t of ['mousemove','mousedown','mouseup','click'])
addEventListener(t,e=>ev.push([t,e.clientX,e.clientY,e.target.tagName]),true)</script>
<body style='margin:0;height:2100px'><div style='height:830px'></div><form method=post action='/x' style='padding:0 32px'>
<input aria-label=IBAN name=a required style='width:300px;height:45px'><br>
<input aria-label=Ben name=b required style='width:300px;height:45px'><br>
<button style='width:326px;height:40px'>Richiedi</button></form>"""


class Sito(http.server.BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def rispondi(self, corpo):
        time.sleep(0.04)
        self.send_response(200)
        self.send_header("Content-Type", "text/html")
        self.send_header("Content-Length", str(len(corpo)))
        self.end_headers()
        self.wfile.write(corpo)

    def do_GET(self):
        self.rispondi(PAGINA)

    def do_POST(self):
        self.rfile.read(int(self.headers["Content-Length"]))
        self.rispondi(PAGINA.replace(b"<title>x", b"<title>fatto"))

    def log_message(self, *_args):
        return


def invia(page):
    page.get_by_label("IBAN").fill("u")
    page.get_by_label("Ben").fill("d")
    page.get_by_role("button").click()


sito = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Sito)
threading.Thread(target=sito.serve_forever, daemon=True).start()
URL = f"http://127.0.0.1:{sito.server_port}/"
riusciti, persi, mosse = 0, [], collections.Counter()
with sync_playwright() as p:
    browser = p.firefox.launch()
    fine = time.time() + secondi
    while time.time() < fine:
        contesto = browser.new_context(viewport={"width": 390, "height": 844}, has_touch=True)
        contesto.tracing.start(screenshots=True, snapshots=True)
        prima = contesto.new_page()
        prima.goto(URL)
        vecchia = contesto.new_page()
        vecchia.goto(URL)
        invia(prima)
        prima.wait_for_function("document.title === 'fatto'")
        if variante != "adesso":
            vecchia.bring_to_front()
        if variante == "puntatore":
            # Conta quanti movimenti del mouse servono prima che la scheda ne riceva uno.
            for numero in range(1, 200):
                vecchia.mouse.move(5 + numero % 2, 5)
                if vecchia.evaluate("ev.length"):
                    break
            mosse[numero] += 1
        try:
            invia(vecchia)
            vecchia.wait_for_function("document.title === 'fatto'", timeout=3000)
            riusciti += 1
        except Error:
            persi.append({"vecchia": vecchia.evaluate("ev"), "prima": prima.evaluate("ev"),
                          "fuoco": vecchia.evaluate("document.activeElement.outerHTML.slice(0, 40)")})
        contesto.tracing.stop()
        contesto.close()
    print(f"ESITO {variante} {browser.version}: riusciti {riusciti}, persi {len(persi)}, movimenti prima del primo ricevuto {dict(mosse)}")
for caso in persi[:8]:
    print("PERSO", json.dumps(caso))
