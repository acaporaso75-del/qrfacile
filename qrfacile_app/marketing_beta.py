"""One launch window, independent of billing. Public links survive expiry."""
import os
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo


def window():
    try:
        start = datetime.fromisoformat(os.environ["QRFACILE_MARKETING_START"])
        if start.tzinfo is None:
            return None
        start = start.astimezone(timezone.utc)
        return start, start + timedelta(days=90)
    except (KeyError, ValueError, OverflowError):
        return None


def enabled():
    dates = window()
    return bool(os.getenv("QRFACILE_MARKETING") == "1" and dates and
                datetime.now(timezone.utc) >= dates[0])


def active(now=None):
    dates = window()
    return bool(os.getenv("QRFACILE_MARKETING") == "1" and dates and
                dates[0] <= (now or datetime.now(timezone.utc)) < dates[1])


def deadline():
    return window()[1].astimezone(ZoneInfo("Europe/Rome")).strftime("%d/%m/%Y alle %H:%M")


def hero():
    return f"""<link rel="stylesheet" href="/static/marketing-hero.css">
    <section class="mktLaunch" aria-labelledby="mktTitle">
      <div><strong>QRFacile Marketing · Beta gratuita di 90 giorni</strong>
      <h1 id="mktTitle">Un solo QR.<br>Cambia offerta quando vuoi.</h1>
      <p>Programma promozioni, offri coupon e scopri quante volte viene aperta la tua pagina. Il QR stampato resta lo stesso.</p>
      <nav aria-label="Prova Marketing"><a href="/app/marketing">Prova Marketing gratis →</a>
      <a href="/wine">QRFacile Wine</a><a href="#mktModules">Tutti i moduli</a></nav>
      <small>Per tutti i clienti fino al {deadline()}, ora italiana. Nessun rinnovo automatico.</small></div>
      <aside aria-label="Esempio di promozione"><b>ANTEPRIMA CAMPAGNA</b>
      <div>Un tramonto<br>in vigna</div><span>Degustazione per due</span>
      <section>Il tuo buono <b>VIGNA15</b></section></aside>
    </section><div id="mktModules"></div>"""
