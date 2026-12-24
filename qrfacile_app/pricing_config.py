# /opt/qrfacile/qrfacile_app/pricing_config.py

"""
Configurazione unica dei prezzi QRFACILE.

Regola commerciale definitiva:
- 1 credito wine = 1 QR vino standard, pagina attiva/modificabile 10 anni.
- 2 crediti wine = 1 QR vino esteso, pagina attiva/modificabile 25 anni.
- Upgrade da 10 a 25 anni = 1 credito wine aggiuntivo.
- I crediti servono per creare nuovi QR o fare upgrade.
- I QR già creati restano online e modificabili per la durata scelta.
- Nuovi crediti senza scadenza, abbonamento obbligatorio o rinnovo automatico.
- Nessuna scadenza retroattiva per i crediti storici.

Importante:
- I pacchetti QR self-service caricano crediti.
- I servizi assistiti NON caricano crediti automaticamente.
- PayPal deve leggere i pacchetti da qui, così pagina prezzi,
  billing e pagamento restano coerenti.
"""

CURRENCY = "EUR"

FREE_WINE_CREDITS_ON_REGISTER = 3

QR_STANDARD_YEARS = 10
QR_EXTENDED_YEARS = 25

QR_STANDARD_CREDIT_COST = 1
QR_EXTENDED_CREDIT_COST = 2
QR_UPGRADE_10_TO_25_CREDIT_COST = 1


# =========================================================
# PACCHETTI QR VINO
# =========================================================

# Catalogo di riferimento dei crediti Wine. Gli ordini nuovi congelano le condizioni.
QR_PACKS = {
    key: {
        "label": label, "subtitle": subtitle, "credit_type": "wine",
        "qty": qty, "amount_cents": gross, "highlight": key == "pro",
        "features": ["Nessun abbonamento obbligatorio", "Nessun rinnovo automatico"],
    }
    for key, label, subtitle, qty, gross in (
        ("start", "Start", "Per piccole cantine", 20, 2900),
        ("pro", "Cantina", "Per aziende con più vini e lotti", 60, 7900),
        ("plus", "Business", "Per grandi produzioni", 200, 19900),
    )
}


HISTORICAL_QR_PACKS = {
    key: {
        "label": label, "subtitle": "Nuove etichette per la tua cantina",
        "credit_type": "wine", "qty": qty, "amount_cents": cents,
        "annual": True, "highlight": key == "annual_winery",
        "features": [
            f"{qty} unità utilizzabili entro 12 mesi",
            "Nessun abbonamento o rinnovo automatico",
            "QR già creati online per 10 o 25 anni, senza rinnovo",
            "Lo stesso QR su tutte le bottiglie della referenza",
            "Prezzo netto + IVA 22%",
        ],
    }
    for key, label, qty, cents in (
        ("annual_start", "Start", 15, 9900),
        ("annual_winery", "Cantina", 50, 17900),
        ("annual_business", "Business", 100, 29900),
    )
}


# =========================================================
# SERVIZI ASSISTITI
# =========================================================

ASSISTED_SERVICES = {
    "assisted_base": {
        "label": "Avvio assistito base",
        "subtitle": "Per piccole cantine o prime etichette",
        "amount_cents": 7900,
        "features": [
            "Supporto iniziale fino a 5 QR",
            "Verifica dati principali",
            "Aiuto alla prima esportazione QR",
            "Servizio opzionale, separato dai crediti",
        ],
    },
    "assisted_winery": {
        "label": "Avvio assistito cantina",
        "subtitle": "Per chi deve partire con più vini o lotti",
        "amount_cents": 14900,
        "features": [
            "Supporto iniziale fino a 20 QR",
            "Organizzazione dati e lotti",
            "Supporto allo studio grafico",
            "Servizio opzionale, separato dai crediti",
        ],
    },
    "massive_import": {
        "label": "Import massivo / grandi cantine",
        "subtitle": "Per aziende con molte referenze o esigenze operative specifiche",
        "amount_cents": None,
        "features": [
            "Importazione dati",
            "Configurazione cantina",
            "Supporto a studi grafici e tipografie",
            "Preventivo personalizzato",
        ],
    },
}


# =========================================================
# HELPERS BASE
# =========================================================

def euro(amount_cents: int | None) -> str:
    if amount_cents is None:
        return "Su richiesta"

    euros = amount_cents / 100

    if euros.is_integer():
        return f"{int(euros)}€"

    return f"{euros:.2f}€".replace(".", ",")


def get_qr_pack(pack_key: str) -> dict | None:
    return QR_PACKS.get((pack_key or "").strip().lower())


def list_qr_packs() -> list[tuple[str, dict]]:
    return list(QR_PACKS.items())


def wine_pack_label(key: str, compact: bool = False) -> str:
    pack = QR_PACKS.get(key)
    if pack:
        if compact:
            return pack["label"]
        return f"{pack['label']} · {pack['qty']} crediti · {euro(pack['amount_cents'])} IVA inclusa"
    if key in HISTORICAL_QR_PACKS:
        return HISTORICAL_QR_PACKS[key]["label"] + " (offerta annuale storica)"
    return "Non disponibile online" if key == "unlimited" else ""


ITALIAN_VAT_PERCENT = 22


def italian_price_breakdown(gross: int) -> dict:
    divisor = 100 + ITALIAN_VAT_PERCENT
    net = (gross * 100 + divisor // 2) // divisor
    return {"net_cents": net, "vat_cents": gross - net, "gross_cents": gross,
            "vat_rate": str(ITALIAN_VAT_PERCENT)}


def list_assisted_services() -> list[tuple[str, dict]]:
    return list(ASSISTED_SERVICES.items())


def credit_cost_for_duration(years: int) -> int:
    try:
        y = int(years)
    except Exception:
        y = QR_STANDARD_YEARS

    if y == QR_EXTENDED_YEARS:
        return QR_EXTENDED_CREDIT_COST

    return QR_STANDARD_CREDIT_COST


def duration_label(years: int) -> str:
    try:
        y = int(years)
    except Exception:
        y = QR_STANDARD_YEARS

    if y == QR_EXTENDED_YEARS:
        return f"{QR_EXTENDED_YEARS} anni · {QR_EXTENDED_CREDIT_COST} crediti"

    return f"{QR_STANDARD_YEARS} anni · {QR_STANDARD_CREDIT_COST} credito"


# =========================================================
# LEGACY / COMPATIBILITA BILLING-PAYPAL
# =========================================================

LEGACY_PACKS = {
    "unlimited": {
        "name": "Unlimited legacy",
        "price": "Non disponibile online",
        "amount_cents": 0,
        "wine_credits": 0,
        "generic_credits": 0,
        "desc": "Piano legacy/deprecato. Non usarlo per nuovi acquisti self-service.",
        "disabled": True,
        "hidden_in_billing": True,
        "kind": "legacy",
    },

    "generic_10": {
        "name": "QR Link 10",
        "price": "€29",
        "amount_cents": 2900,
        "wine_credits": 0,
        "generic_credits": 10,
        "desc": "10 crediti per QR link esterni/generici.",
        "kind": "generic_credits",
        # QRFacile Link is sold to everyone, consumers included: the price is
        # VAT included (net 23.77 + VAT 22% 5.23 in Italy).
        "prices_include_vat": True,
    },

    "assistenza_continuativa": {
        "name": "Assistenza QRFACILE Continuativa",
        "price": "1200€ / anno",
        "amount_cents": 120000,
        "wine_credits": 0,
        "generic_credits": 0,
        "desc": "Supporto professionale continuativo, gestione ricorrente e priorità operativa QRFACILE.",
        "kind": "assisted_service",
    },
}


ASSISTED_SERVICE_ALIASES = {
    "assistenza_start": "assisted_base",
    "assistenza_completa": "assisted_winery",
    "assistenza_premium": "massive_import",

    "assisted_base": "assisted_base",
    "assisted_winery": "assisted_winery",
    "massive_import": "massive_import",
}


# =========================================================
# ADAPTERS
# =========================================================

def _desc_from_features(data: dict) -> str:
    features = [
        str(x).strip()
        for x in (data.get("features") or [])
        if str(x).strip()
    ]

    return ". ".join(features[:2]) + ("." if features else "")


def _qr_pack_payload(key: str, pack: dict) -> dict:
    qty = int(pack.get("qty") or 0)

    return {
        "name": pack.get("label") or key,
        "price": euro(pack.get("amount_cents")) + (" / pacchetto + IVA 22%" if pack.get("annual") else ""),
        "amount_cents": int(pack.get("amount_cents") or 0),

        "wine_credits":
            qty if (pack.get("credit_type") or "wine") == "wine" else 0,

        "generic_credits":
            qty if pack.get("credit_type") == "generic" else 0,

        "desc":
            _desc_from_features(pack)
            or (pack.get("subtitle") or ""),

        "subscription": False,
        "kind": "annual_wine" if pack.get("annual") else "qr_pack",
        "annual": bool(pack.get("annual")),
        "prices_exclude_vat": bool(pack.get("annual")),
        "highlight": bool(pack.get("highlight")),
    }


def _assisted_payload(
    requested_key: str,
    service_key: str,
    service: dict,
) -> dict:

    amount = service.get("amount_cents")
    disabled = amount is None or int(amount or 0) <= 0

    return {
        "name": service.get("label") or requested_key,

        "price":
            euro(amount)
            if amount is not None
            else "Su richiesta",

        "amount_cents": int(amount or 0),

        "wine_credits": 0,
        "generic_credits": 0,

        "desc":
            _desc_from_features(service)
            or (service.get("subtitle") or ""),

        "subscription": False,
        "disabled": disabled,
        "hidden_in_billing": disabled,
        "kind": "assisted_service",
        "canonical_key": service_key,
    }


# =========================================================
# PUBLIC API
# =========================================================

# Checkout versions predating commercial_snapshot. Match both the identifier and
# the amount actually agreed. These audited conditions are independent of the sale catalogue.
HISTORIC_ENTITLEMENTS = {
    # (pack, EUR cents): (Wine credits, generic credits, historical plan days)
    ("start", 7900): (20, 0, 365), ("pro", 14900): (60, 0, 365),
    ("plus", 24900): (150, 0, 365), ("unlimited", 39900): (999999, 0, 365),
    ("start", 2900): (20, 0, 0), ("pro", 7900): (60, 0, 0),
    ("plus", 19900): (200, 0, 0), ("cantina", 7900): (60, 0, 0),
    ("business", 19900): (200, 0, 0), ("generic_10", 2900): (0, 10, 0),
    ("assistenza_start", 4900): (0, 0, 0), ("assistenza_start", 7900): (0, 0, 0),
    ("assistenza_completa", 14900): (0, 0, 0), ("assistenza_premium", 29900): (0, 0, 0),
    ("assistenza_continuativa", 120000): (0, 0, 0),
    ("assisted_base", 7900): (0, 0, 0), ("assisted_winery", 14900): (0, 0, 0),
}


def get_purchase_pack(pack_key: str) -> dict | None:
    key = (pack_key or "").strip().lower()

    # QR canonici
    if key in QR_PACKS:
        return _qr_pack_payload(key, QR_PACKS[key])

    # Preserve historical entitlements. Never reinterpret an old order at new prices.
    if key in HISTORICAL_QR_PACKS:
        payload = _qr_pack_payload(key, HISTORICAL_QR_PACKS[key])
        payload.update(disabled=True, hidden_in_billing=True)
        return payload

    # servizi assistiti + alias legacy
    if key in ASSISTED_SERVICE_ALIASES:
        service_key = ASSISTED_SERVICE_ALIASES[key]
        service = ASSISTED_SERVICES.get(service_key)

        if service:
            return _assisted_payload(
                key,
                service_key,
                service,
            )

    # legacy
    if key in LEGACY_PACKS:
        return dict(LEGACY_PACKS[key])

    return None


def list_billing_packs() -> list[tuple[str, dict]]:
    keys = [
        *QR_PACKS.keys(),

        "generic_10",

        "assistenza_start",
        "assistenza_completa",
        "assistenza_premium",

        "assistenza_continuativa",

        "unlimited",
    ]

    out = []

    for key in keys:
        data = get_purchase_pack(key)

        if data:
            out.append((key, data))

    return out



# =========================================================
# QRFACILE LINK: VAT INCLUDED, ITALY + FOREIGN CUSTOMERS
# =========================================================

LINK_PACK_KEY = "generic_10"

# EU-wide yearly threshold (EUR 10,000) for B2C electronic services: under it
# Italian VAT applies to EU consumers, over it the destination rate (OSS).
OSS_THRESHOLD_CENTS = 1_000_000

# Standard VAT rates by ISO country code. Validate with accountant before
# enabling foreign sales: rates change (e.g. FI 25.5 from 9/2024, RO 21 from
# 8/2025, EE 24 from 7/2025, SK 23 from 2025).
EU_VAT_RATES: dict[str, str] = {
    "AT": "20", "BE": "21", "BG": "20", "CY": "19", "CZ": "21", "DE": "19",
    "DK": "25", "EE": "24", "GR": "24", "ES": "21", "FI": "25.5", "FR": "20",
    "HR": "25", "HU": "27", "IE": "23", "IT": "22", "LT": "21", "LU": "17",
    "LV": "21", "MT": "18", "NL": "21", "PL": "23", "PT": "23", "RO": "21",
    "SE": "25", "SI": "22", "SK": "23",
}

# Danea Easyfatt VAT codes for foreign sales. Placeholder values: validate
# with accountant (nature codes and wording of the invoice note).
FOREIGN_VAT_CODES: dict[str, dict] = {
    "eu_reverse_charge": {
        "perc": 0,
        "class": "Non imponibile",
        "description": "N2.1 - Non soggetta art. 7-ter DPR 633/72",
        "note": "Reverse charge - art. 196 Direttiva 2006/112/CE",
    },
    "extra_eu": {
        "perc": 0,
        "class": "Non imponibile",
        "description": "N2.1 - Non soggetta art. 7-ter / 7-septies DPR 633/72",
        "note": "Operazione non soggetta a IVA in Italia (art. 7-ter / 7-septies DPR 633/72)",
    },
    "eu_consumer_oss": {
        "perc": 0,
        "class": "Escluso",
        "description": "OSS - IVA del Paese del consumatore",
        "note": "IVA assolta nel Paese del consumatore tramite regime OSS",
    },
}
