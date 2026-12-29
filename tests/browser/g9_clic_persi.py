"""TEMPORANEO: due schede nella stessa finestra di Firefox. Quanti clic si perdono e in quale scheda finiscono."""
import http.server
import json
import sys
import threading
import time

from playwright.sync_api import Error, sync_playwright

variante, secondi = sys.argv[1], float(sys.argv[2])
PAGINA = b"""<!doctype html><title>x</title><link rel=icon href='data:,'><script>
window.ev=[];for(const t of ['pointerdown','mousemove','mousedown','mouseup','click','focus','blur','visibilitychange','scroll'])
addEventListener(t,e=>ev.push([t,Math.round(performance.now()),e.target.tagName||'finestra']),true)</script>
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
TRACCIA = variante != "senza_traccia"
PREFERENZE = {"formhistory": {"browser.formfill.enable": False}}.get(variante, {})
riusciti, persi, buoni, secondo = 0, [], [], 0


def fatto(page, attesa=3000):
    try:
        page.wait_for_function("document.title === 'fatto'", timeout=attesa)
    except Error:
        return False
    return True


with sync_playwright() as p:
    browser = p.firefox.launch(firefox_user_prefs=PREFERENZE)
    fine = time.time() + secondi
    while time.time() < fine:
        def nuovo():
            contesto = browser.new_context(viewport={"width": 390, "height": 844}, has_touch=True)
            if TRACCIA:
                contesto.tracing.start(screenshots=True, snapshots=True)
            return contesto

        contesti = [nuovo()]
        prima = contesti[0].new_page()
        prima.goto(URL)
        if variante == "una_finestra":
            vecchia = prima
        else:
            if variante == "due_contesti":
                contesti.append(nuovo())
            vecchia = contesti[-1].new_page()
            vecchia.goto(URL)
        if variante != "senza_primo_clic":
            invia(prima)
            assert fatto(prima), prima.evaluate("ev")
        if variante == "una_finestra":
            prima.goto(URL)
        if variante == "riposo":
            vecchia.bring_to_front()
            vecchia.wait_for_timeout(1000)
        if variante == "senza_campi":
            vecchia.evaluate("document.forms[0].noValidate = true")
            vecchia.get_by_role("button").click()
        elif variante == "riposo_dopo_campi":
            vecchia.get_by_label("IBAN").fill("u")
            vecchia.get_by_label("Ben").fill("d")
            vecchia.bring_to_front()
            vecchia.wait_for_timeout(1000)
            vecchia.get_by_role("button").click()
        else:
            invia(vecchia)
        if fatto(vecchia):
            riusciti += 1
        else:
            persi.append(vecchia.evaluate("ev"))
            vecchia.get_by_role("button").click()
            secondo += fatto(vecchia)
        for contesto in contesti:
            if TRACCIA:
                contesto.tracing.stop()
            contesto.close()
    print(f"ESITO {variante} {browser.version}: riusciti {riusciti}, persi {len(persi)}, secondo clic arrivato {secondo}")
for caso in persi[:6]:
    print("PERSO", json.dumps(caso))
