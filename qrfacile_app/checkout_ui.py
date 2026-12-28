from __future__ import annotations

import os

from fastapi import Request

from qrfacile_app.auth_core import COOKIE
from qrfacile_app.csrf_core import csrf_input
from qrfacile_app.ui_shell import LINK_OFF, esc
from qrfacile_app.pricing_config import get_purchase_pack, euro, italian_price_breakdown


def _not_signed_in(request: Request) -> bool:
    return not request.cookies.get(COOKIE)


def paypal_checkout_form(
    request: Request,
    *,
    pack: str,
    button_label: str = "Acquista ora",
    button_class: str = "btn btn-primary",
    billing_winery_id: int = 0,
    disabled: bool = False,
    disabled_label: str = "Non acquistabile online",
    style: str = "",
    link_on: bool = True,
) -> str:
    live = os.getenv("PAYPAL_MODE", "").strip().lower() == "live"
    if pack == "generic_10" and live and not link_on:
        # In vendita reale il pagamento sarebbe rifiutato e le condizioni di Link non si possono aprire.
        return f'<p class="note" style="margin-top:auto">{LINK_OFF}: per ora il pacchetto non si può acquistare.</p>'
    winery_input = (
        f'<input type="hidden" name="billing_winery_id" value="{int(billing_winery_id)}">'
        if billing_winery_id else ""
    )
    disabled_attr = " disabled aria-disabled=\"true\"" if disabled else ""
    label = disabled_label if disabled else button_label
    style_attr = f' style="{esc(style)}"' if style else ""
    fiscal_html = ''
    product = get_purchase_pack(pack) or {}
    if product.get('kind') == 'qr_pack':
        quote = italian_price_breakdown(product['amount_cents'])
        fiscal_html = f'''<p>Imponibile {euro(quote['net_cents'])} + IVA ordinaria italiana {quote['vat_rate']}% {euro(quote['vat_cents'])}.
        Totale da pagare: <strong>{euro(quote['gross_cents'])}</strong>. I crediti sono senza scadenza;
        non è un abbonamento e non prevede rinnovo automatico.</p>
        <label><input type="checkbox" name="fiscal_confirmation" value="IT_ORDINARY" required>
        Confermo acquisto professionale con sede fiscale in Italia, regime IVA ordinario
        e accetto il totale e le <a href="/terms" style="text-decoration:underline !important;text-underline-offset:.15em">condizioni di acquisto</a>:
        i QR creati restano attivi per la durata scelta.
        Lo stesso QR è utilizzabile sulle bottiglie della medesima referenza; vino, annata o lotto differenti richiedono un nuovo QR.
        Per estero o regimi speciali: <a href="/support" style="text-decoration:underline !important;text-underline-offset:.15em">richiedi preventivo</a>.</label>'''
    if pack == "generic_10" and live:
        quote = italian_price_breakdown(product["amount_cents"])
        fiscal_html = f'''<p>QR Link 10 · 10 crediti Link per imprese italiane.
        Totale {euro(quote["gross_cents"])} IVA inclusa, di cui IVA {euro(quote["vat_cents"])}.
        Acquisto singolo senza rinnovo automatico.</p>
        <p>Consulta le <a href="/terms">condizioni</a> e
        <a href="/privacy">l’informativa privacy</a>. Prima di acquistare
        <a href="/app/link">apri Link e verifica le condizioni del modulo</a>.</p>
        <label><input type="checkbox" name="fiscal_confirmation" value="IT_ORDINARY" required>
        Acquisto per la mia impresa con sede fiscale in Italia in regime IVA ordinario.
        Accetto il prezzo totale e le condizioni di acquisto.</label>'''
        if not disabled:
            label = "Ordine con obbligo di pagare · " + euro(quote["gross_cents"])
    accessible = ""
    if not disabled and (product.get("kind") == "qr_pack" or pack == "generic_10"):
        wine = product.get("wine_credits")
        credits = f"{wine} crediti Wine" if wine else f"{product['generic_credits']} crediti Link"
        total = euro(product["amount_cents"])
        details = f"{label} · {product['name']} · {credits}"
        if total not in label:
            details += f" · Totale {total}"
        accessible = f' aria-label="{esc(details)}"'
    if _not_signed_in(request):
        # A visitor signs in first and then finds the packs. Posting the order from here
        # would lead, after the login, to an address that only accepts the checkout form.
        return f"""
    <form method="get" action="/login"{style_attr}>
      <input type="hidden" name="next" value="/app/billing">
      <input type="hidden" name="pack" value="{esc(pack)}">
      {fiscal_html}
      <button class="{esc(button_class)}" type="submit" data-paypal-submit{disabled_attr}{accessible}>
        {esc(label)}
      </button>
    </form>
    """
    return f"""
    <form method="post" action="/paypal/start" data-paypal-checkout{style_attr}>
      {csrf_input(request)}
      <input type="hidden" name="pack" value="{esc(pack)}">
      {winery_input}
      {fiscal_html}
      <button class="{esc(button_class)}" type="submit" data-paypal-submit{disabled_attr}{accessible}>
        {esc(label)}
      </button>
      <div class="checkoutStatus" data-paypal-status role="status" aria-live="polite" hidden></div>
    </form>
    """


def paypal_checkout_script() -> str:
    return """
    <script>
    document.addEventListener('submit', function (event) {
      const form = event.target.closest('form[data-paypal-checkout]');
      if (!form) return;
      if (form.dataset.submitting === 'true') {
        event.preventDefault();
        return;
      }
      form.dataset.submitting = 'true';
      const button = form.querySelector('[data-paypal-submit]');
      const status = form.querySelector('[data-paypal-status]');
      if (button) {
        button.dataset.label = button.textContent;
        button.disabled = true;
        button.setAttribute('aria-busy', 'true');
        button.textContent = 'Connessione a PayPal...';
      }
      if (status) {
        status.hidden = false;
        status.textContent = 'Connessione sicura a PayPal in corso.';
      }
    });
    // Back from PayPal: the browser may restore this page as it was left, with the button still blocked.
    window.addEventListener('pageshow', function (event) {
      if (!event.persisted) return;
      document.querySelectorAll('form[data-paypal-checkout]').forEach(function (form) {
        if (form.dataset.submitting !== 'true') return;
        // A request key is valid for one attempt only: a new page brings a new one.
        if (form.querySelector('[name=request_key]')) {
          window.location.reload();
          return;
        }
        delete form.dataset.submitting;
        const button = form.querySelector('[data-paypal-submit]');
        const status = form.querySelector('[data-paypal-status]');
        if (button) {
          button.disabled = false;
          button.removeAttribute('aria-busy');
          button.textContent = button.dataset.label;
        }
        if (status) status.hidden = true;
      });
    });
    </script>
    """
