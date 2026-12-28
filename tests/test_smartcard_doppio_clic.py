"""Doppio invio di acquisto SmartCard e accesso del collaboratore: un solo effetto (PostgreSQL, PayPal finto)."""
from __future__ import annotations

from types import SimpleNamespace

import psycopg
import pytest
from psycopg.rows import dict_row

from qrfacile_app import auth_core, business_card_ui, paypal_ui, smartcard_sales
from tests.test_billing_paypal_checkout import _ProviderResponse
from tests.test_doppio_invio import CARDS, SQL, existing, site  # noqa: F401 - fixture condivisa
from tests.test_link_app_area import area  # noqa: F401 - fixture condivisa

pytestmark = pytest.mark.integration
TOGETHER = pytest.mark.parametrize("together", [True, False], ids=["insieme", "di seguito"])
APPROVE = "https://www.sandbox.paypal.com/checkoutnow?token=PROVA"


def twice(site, action, fields, together):  # noqa: F811
    return site.send_twice(action, fields) if together else [site.send(action, fields) for _ in range(2)]


# --- Accesso del collaboratore alla bozza ----------------------------------

@pytest.fixture
def shared(site):  # noqa: F811
    """Biglietto salvato, con i dati per dare l'accesso agli account 2 e 3."""
    site.sql("INSERT INTO users (email, role) VALUES ('third@example.test', 'studio')")
    path, _ = existing(site)
    action = path + "/delegate"

    def give(user, email):
        return {**site.open(path, action), "editor_email": email, "editor_code": business_card_ui.collaborator_code(user)}

    return SimpleNamespace(path=path, action=action, second=lambda: give(2, "other@example.test"),
                           third=lambda: give(3, "third@example.test"),
                           remove=lambda: {**site.open(path, action), "editor_email": "", "editor_code": ""})


@TOGETHER
def test_access_given_twice_is_saved_once(site, shared, together):  # noqa: F811
    before = site.card()["revision"]
    answers = twice(site, shared.action, shared.second(), together)
    assert [(a.status_code, a.headers.get("location")) for a in answers] == [(303, shared.path)] * 2
    assert (site.card()["editor_user_id"], site.card()["revision"]) == (2, before + 1)


@TOGETHER
def test_access_removed_twice_is_saved_once(site, shared, together):  # noqa: F811
    assert site.send(shared.action, shared.second()).status_code == 303
    before = site.card()["revision"]
    answers = twice(site, shared.action, shared.remove(), together)
    assert [(a.status_code, a.headers.get("location")) for a in answers] == [(303, shared.path)] * 2
    assert (site.card()["editor_user_id"], site.card()["revision"]) == (None, before + 1)


def test_old_page_cannot_change_the_collaborator(site, shared):  # noqa: F811
    """Solo l'invio identico viene riconosciuto: una pagina vecchia riceve ancora l'avviso."""
    second, third, remove = shared.second(), shared.third(), shared.remove()
    assert site.send(shared.action, second).status_code == 303
    saved = site.card()
    assert [site.send(shared.action, late).status_code for late in (third, remove)] == [409, 409]
    assert site.card() == saved
    # Dopo un'altra modifica nemmeno il primo invio vale piu'.
    assert site.send(shared.action, shared.third()).status_code == 303
    assert site.send(shared.action, second).status_code == 409
    assert site.card()["editor_user_id"] == 3


# --- Acquisto SmartCard -----------------------------------------------------

@pytest.fixture
def shop(site, area, monkeypatch):  # noqa: F811
    """Prova gratuita finita e vendite accese. Il nome del database di staging e' simulato nello schema di prova."""
    area.sql(
        """
        CREATE FUNCTION public.current_database() RETURNS name LANGUAGE sql STABLE AS $$ SELECT 'qrfacile_staging_db'::name $$;
        CREATE TABLE wineries (id bigserial PRIMARY KEY, owner_user_id bigint);
        CREATE TABLE orders (
          id bigserial PRIMARY KEY, user_id bigint, billing_winery_id bigint, pack text, qty int, amount_cents int,
          currency text, payment_environment text, commercial_snapshot jsonb, status text, created_at bigint,
          paypal_order_id text, paypal_capture_requested_at timestamptz, paid_at bigint);
        CREATE TABLE smartcard_sales (order_id bigint PRIMARY KEY, owner_id bigint, environment text, seats int,
          starts_at timestamptz, ends_at timestamptz);
        CREATE TABLE module_checkout_requests (owner_id bigint, request_key text, PRIMARY KEY (owner_id, request_key));
        INSERT INTO billing_profiles (user_id, customer_type, country, name, vat_number, sdi, address, postcode, city, province)
        VALUES (1,'company','IT','Ditta Prova','12345678903','ABC1234','Via delle Prove 1','82100','Benevento','BN');
        """
    )
    area.sql((SQL / "2026_smartcard_trials.sql").read_text(encoding="utf-8"))
    area.sql("""INSERT INTO smartcard_trials (owner_id, started_at, expires_at)
                VALUES (1, now() - interval '100 days', now() - interval '100 days' + interval '2160 hours')""")
    for name, value in (("QRFACILE_SMARTCARD_TRIAL", "1"), ("QRFACILE_SMARTCARD_SALES", "1"), ("PAYPAL_MODE", "sandbox")):
        monkeypatch.setenv(name, value)
    sent = []

    def post(url, **kwargs):
        sent.append(kwargs["json"])
        return _ProviderResponse(payload={"id": f"PP-{len(sent)}", "links": [{"rel": "approve", "href": APPROVE}]})

    monkeypatch.setattr(smartcard_sales, "preview", lambda: True)
    def signed_in(request, *_):
        # L'elenco dei biglietti legge l'utente anche dallo stato della richiesta, come dopo un accesso vero.
        request.state._auth_user = dict(site.user)
        return dict(site.user)

    monkeypatch.setattr(auth_core, "require_any_role", signed_in)
    monkeypatch.setattr(paypal_ui, "PAYPAL_MODE", "sandbox")
    monkeypatch.setattr(paypal_ui, "is_enabled", lambda key: False)
    monkeypatch.setattr(paypal_ui, "require_any_role", signed_in)
    monkeypatch.setattr(paypal_ui, "_paypal_token", lambda: "finto")
    monkeypatch.setattr(paypal_ui.requests, "post", post)
    monkeypatch.setattr(paypal_ui, "pg", lambda: psycopg.connect(
        area.url, row_factory=dict_row, options="-c search_path=public,pg_catalog"))
    site.app.include_router(paypal_ui.router)
    return SimpleNamespace(sent=sent, orders=lambda: site.sql("SELECT * FROM orders ORDER BY id"),
                           form=lambda: {**site.open(CARDS, "/paypal/start"), "fiscal_confirmation": "IT_ORDINARY"})


@TOGETHER
def test_smartcard_bought_twice_is_one_order(site, shop, together):  # noqa: F811
    answers = twice(site, "/paypal/start", shop.form(), together)
    assert sorted(a.status_code for a in answers) == [303, 409]
    good, repeated = sorted(answers, key=lambda a: a.status_code)
    assert good.headers["location"] == APPROVE
    assert repeated.json()["detail"] == "Hai già un pagamento SmartCard in corso. Controlla gli ordini prima di riprovare."
    order, = shop.orders()
    assert (order["pack"], order["status"], order["amount_cents"]) == ("pass_social1", "pending", 990)
    assert len(shop.sent) == 1


def test_two_opened_pages_are_still_one_order(site, shop):  # noqa: F811
    first, second = shop.form(), shop.form()
    assert first["request_key"] != second["request_key"]
    assert [site.send("/paypal/start", f).status_code for f in (first, second)] == [303, 409]
    assert len(shop.orders()) == len(shop.sent) == 1
