-- SCHEMA DI PROVA: NON E' LO SCHEMA DI PRODUZIONE.
--
-- Nel repository mancano le tabelle di base (users, wineries, qr_items, ...):
-- sql/ contiene solo le migrazioni successive. Queste definizioni sono state
-- ricavate leggendo le query in qrfacile_app/ e i DDL dei test esistenti.
-- Tipi, vincoli e indici reali possono essere diversi: una prova verde qui non
-- dimostra che una migrazione funzioni in produzione.
-- Le migrazioni vere di sql/ vengono applicate dopo, da ambiente.py.

CREATE TABLE users (
    id BIGSERIAL PRIMARY KEY,
    email TEXT NOT NULL UNIQUE,
    pass_hash TEXT NOT NULL,
    role TEXT NOT NULL,
    created_at BIGINT NOT NULL,
    email_verified INTEGER NOT NULL DEFAULT 0,
    admin_active_winery_id BIGINT,
    last_mode TEXT,
    last_qr_type TEXT,
    pref_lock_qr_type INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE sessions (
    token TEXT PRIMARY KEY,
    user_id BIGINT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    created_at BIGINT NOT NULL
);

CREATE TABLE password_reset_tokens (
    id BIGSERIAL PRIMARY KEY,
    user_id BIGINT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    token_hash TEXT NOT NULL UNIQUE,
    created_at BIGINT NOT NULL,
    expires_at BIGINT NOT NULL,
    used_at BIGINT,
    request_ip TEXT
);

CREATE TABLE wineries (
    id BIGSERIAL PRIMARY KEY,
    owner_user_id BIGINT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    name TEXT NOT NULL,
    vat TEXT,
    sdi TEXT,
    pec TEXT,
    phone TEXT,
    city TEXT,
    province TEXT,
    logo_path TEXT,
    created_at BIGINT NOT NULL
);

CREATE TABLE studios (
    id BIGSERIAL PRIMARY KEY,
    user_id BIGINT NOT NULL UNIQUE REFERENCES users(id) ON DELETE CASCADE,
    company_name TEXT NOT NULL,
    vat TEXT,
    sdi TEXT,
    pec TEXT,
    contact_name TEXT,
    contact_phone TEXT,
    billing_address TEXT,
    billing_city TEXT,
    billing_cap TEXT,
    billing_province TEXT,
    billing_country TEXT,
    created_at BIGINT NOT NULL
);

CREATE TABLE studio_clients (
    id BIGSERIAL PRIMARY KEY,
    studio_user_id BIGINT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    winery_id BIGINT NOT NULL REFERENCES wineries(id) ON DELETE CASCADE,
    can_view BOOLEAN NOT NULL DEFAULT TRUE,
    can_edit BOOLEAN NOT NULL DEFAULT FALSE,
    can_create BOOLEAN NOT NULL DEFAULT FALSE,
    recommended_pack TEXT,
    created_at BIGINT NOT NULL
);

CREATE TABLE studio_invites (
    id BIGSERIAL PRIMARY KEY,
    token TEXT NOT NULL,
    winery_id BIGINT,
    inviter_user_id BIGINT,
    studio_email TEXT NOT NULL,
    can_view BOOLEAN NOT NULL DEFAULT TRUE,
    can_edit BOOLEAN NOT NULL DEFAULT FALSE,
    can_create BOOLEAN NOT NULL DEFAULT FALSE,
    created_at BIGINT NOT NULL,
    expires_at BIGINT NOT NULL,
    used_at BIGINT,
    used_by_user_id BIGINT,
    recommended_pack TEXT
);

CREATE TABLE qr_items (
    id BIGSERIAL PRIMARY KEY,
    owner_user_id BIGINT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    winery_id BIGINT REFERENCES wineries(id) ON DELETE CASCADE,
    qr_type TEXT NOT NULL,
    status TEXT NOT NULL,
    slug TEXT UNIQUE,
    title TEXT,
    has_back INTEGER NOT NULL DEFAULT 0,
    public_path TEXT,
    payload JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_at BIGINT NOT NULL,
    updated_at BIGINT NOT NULL,
    CONSTRAINT qr_items_qr_type_check CHECK (qr_type IN ('cantina', 'modulare', 'external'))
);

CREATE TABLE wines_master (
    id BIGSERIAL PRIMARY KEY,
    winery_id BIGINT NOT NULL REFERENCES wineries(id) ON DELETE CASCADE,
    name TEXT NOT NULL,
    created_at BIGINT NOT NULL,
    updated_at BIGINT NOT NULL
);

CREATE TABLE qr_wines (
    id BIGSERIAL PRIMARY KEY,
    qr_item_id BIGINT NOT NULL REFERENCES qr_items(id) ON DELETE CASCADE,
    winery_id BIGINT NOT NULL REFERENCES wineries(id) ON DELETE CASCADE,
    wine_master_id BIGINT REFERENCES wines_master(id) ON DELETE SET NULL,
    wine_name TEXT NOT NULL,
    vintage TEXT,
    lot TEXT,
    alcohol TEXT,
    volume_ml INTEGER,
    qr_duration_years INTEGER NOT NULL DEFAULT 10,
    contains_sulfites BOOLEAN NOT NULL DEFAULT FALSE,
    contains_egg BOOLEAN NOT NULL DEFAULT FALSE,
    contains_milk BOOLEAN NOT NULL DEFAULT FALSE,
    expires_at BIGINT NOT NULL,
    created_at BIGINT NOT NULL,
    updated_at BIGINT NOT NULL,
    CONSTRAINT uq_qr_wines_qr_item_id UNIQUE (qr_item_id)
);

CREATE TABLE wine_labels (
    id BIGSERIAL PRIMARY KEY,
    wine_id BIGINT NOT NULL REFERENCES qr_wines(id) ON DELETE CASCADE,
    winery_id BIGINT NOT NULL REFERENCES wineries(id) ON DELETE CASCADE,
    qr_item_id BIGINT NOT NULL REFERENCES qr_items(id) ON DELETE CASCADE,
    label_type TEXT NOT NULL,
    language TEXT NOT NULL DEFAULT 'it',
    lot_override TEXT,
    title_override TEXT,
    active BOOLEAN NOT NULL DEFAULT TRUE,
    public_enabled BOOLEAN NOT NULL DEFAULT FALSE,
    published_at BIGINT,
    label_img_original TEXT,
    label_img_optimized TEXT,
    label_img_thumb TEXT,
    created_by_user_id BIGINT,
    created_at BIGINT NOT NULL,
    updated_at BIGINT NOT NULL
);

CREATE TABLE label_collaborators (
    id BIGSERIAL PRIMARY KEY,
    wine_label_id BIGINT NOT NULL REFERENCES wine_labels(id) ON DELETE CASCADE,
    collaborator_user_id BIGINT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    role TEXT NOT NULL,
    can_view BOOLEAN NOT NULL DEFAULT TRUE,
    can_edit BOOLEAN NOT NULL DEFAULT FALSE,
    can_media BOOLEAN NOT NULL DEFAULT FALSE,
    can_export BOOLEAN NOT NULL DEFAULT FALSE,
    can_publish BOOLEAN NOT NULL DEFAULT FALSE,
    commission_rate NUMERIC NOT NULL DEFAULT 0,
    active BOOLEAN NOT NULL DEFAULT TRUE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE invites (
    id BIGSERIAL PRIMARY KEY,
    token TEXT NOT NULL,
    inviter_user_id BIGINT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    inviter_role TEXT NOT NULL,
    invitee_email TEXT NOT NULL,
    target_role TEXT NOT NULL,
    label_id BIGINT REFERENCES wine_labels(id) ON DELETE CASCADE,
    permissions_json JSONB NOT NULL DEFAULT '{}'::jsonb,
    status TEXT NOT NULL DEFAULT 'pending',
    expires_at TIMESTAMPTZ NOT NULL,
    accepted_at TIMESTAMPTZ,
    accepted_by_user_id BIGINT REFERENCES users(id) ON DELETE SET NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE ingredients_master (id BIGSERIAL PRIMARY KEY, name TEXT NOT NULL UNIQUE);
CREATE TABLE allergens_master (id BIGSERIAL PRIMARY KEY, name TEXT NOT NULL UNIQUE);

CREATE TABLE wine_ingredients (
    wine_id BIGINT NOT NULL REFERENCES qr_wines(id) ON DELETE CASCADE,
    ingredient_id BIGINT NOT NULL REFERENCES ingredients_master(id),
    PRIMARY KEY (wine_id, ingredient_id)
);

CREATE TABLE wine_allergens (
    id BIGSERIAL PRIMARY KEY,
    wine_id BIGINT NOT NULL REFERENCES qr_wines(id) ON DELETE CASCADE,
    allergen_id BIGINT REFERENCES allergens_master(id),
    custom_text TEXT
);

CREATE TABLE wine_nutrition (
    wine_id BIGINT PRIMARY KEY REFERENCES qr_wines(id) ON DELETE CASCADE,
    energy_kj NUMERIC,
    energy_kcal NUMERIC,
    fat NUMERIC NOT NULL DEFAULT 0,
    saturates NUMERIC NOT NULL DEFAULT 0,
    carbs NUMERIC NOT NULL DEFAULT 0,
    sugars NUMERIC NOT NULL DEFAULT 0,
    protein NUMERIC NOT NULL DEFAULT 0,
    salt NUMERIC NOT NULL DEFAULT 0,
    updated_at BIGINT
);

CREATE TABLE wine_meta (
    wine_id BIGINT PRIMARY KEY REFERENCES qr_wines(id) ON DELETE CASCADE,
    extra_ingredients TEXT,
    story_text TEXT,
    public_theme TEXT,
    updated_at BIGINT
);

CREATE TABLE wine_recycle_items (
    wine_id BIGINT NOT NULL REFERENCES qr_wines(id) ON DELETE CASCADE,
    component TEXT NOT NULL,
    product TEXT,
    code TEXT,
    extra_code TEXT,
    note TEXT,
    updated_at BIGINT,
    PRIMARY KEY (wine_id, component)
);

CREATE TABLE wine_assets (
    id BIGSERIAL PRIMARY KEY,
    wine_id BIGINT NOT NULL REFERENCES qr_wines(id) ON DELETE CASCADE,
    kind TEXT NOT NULL,
    img_original TEXT,
    img_optimized TEXT,
    img_thumb TEXT,
    updated_at BIGINT NOT NULL,
    UNIQUE (wine_id, kind)
);

CREATE TABLE credit_ledger (
    id BIGSERIAL PRIMARY KEY,
    user_id BIGINT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    credit_type TEXT NOT NULL,
    delta INTEGER NOT NULL,
    reason TEXT,
    ref_table TEXT,
    ref_id BIGINT,
    created_at BIGINT NOT NULL
);

CREATE TABLE orders (
    id BIGSERIAL PRIMARY KEY,
    user_id BIGINT NOT NULL REFERENCES users(id),
    billing_winery_id BIGINT REFERENCES wineries(id),
    pack TEXT NOT NULL,
    qty INTEGER NOT NULL DEFAULT 1,
    amount_cents INTEGER NOT NULL,
    currency TEXT NOT NULL DEFAULT 'EUR',
    status TEXT NOT NULL DEFAULT 'pending',
    paypal_order_id TEXT,
    paypal_capture_id TEXT,
    paid_at BIGINT,
    created_at BIGINT NOT NULL
);

CREATE TABLE subscriptions (
    id BIGSERIAL PRIMARY KEY,
    user_id BIGINT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    winery_id BIGINT REFERENCES wineries(id) ON DELETE CASCADE,
    plan TEXT NOT NULL,
    status TEXT NOT NULL,
    starts_at BIGINT NOT NULL,
    expires_at BIGINT NOT NULL,
    source_order_id BIGINT,
    created_at BIGINT NOT NULL,
    updated_at BIGINT NOT NULL
);

CREATE TABLE publish_override_requests (
    id BIGSERIAL PRIMARY KEY,
    wine_id BIGINT NOT NULL REFERENCES qr_wines(id) ON DELETE CASCADE,
    winery_id BIGINT NOT NULL REFERENCES wineries(id) ON DELETE CASCADE,
    requested_by_user_id BIGINT NOT NULL REFERENCES users(id),
    status TEXT NOT NULL DEFAULT 'pending',
    missing_fields TEXT,
    reason TEXT,
    reviewed_by_user_id BIGINT,
    reviewed_at BIGINT,
    created_at BIGINT NOT NULL,
    updated_at BIGINT NOT NULL
);

CREATE TABLE payout_requests (
    id BIGSERIAL PRIMARY KEY,
    studio_user_id BIGINT NOT NULL REFERENCES users(id),
    amount_eur NUMERIC NOT NULL,
    iban TEXT,
    beneficiary TEXT,
    status TEXT NOT NULL DEFAULT 'requested',
    requested_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    decided_at TIMESTAMPTZ,
    paid_at TIMESTAMPTZ,
    admin_note TEXT
);

CREATE TABLE legacy_pages (
    id BIGSERIAL UNIQUE,
    wp_id BIGINT,
    slug TEXT PRIMARY KEY,
    title TEXT,
    content_html TEXT,
    source_url TEXT,
    active BOOLEAN NOT NULL DEFAULT TRUE,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- Voci inventate dei cataloghi: quelle di produzione non sono nel repository.
INSERT INTO ingredients_master (name) VALUES
    ('Uva'), ('Anidride solforosa'), ('Mosto concentrato rettificato');
INSERT INTO allergens_master (name) VALUES ('Solfiti'), ('Latte'), ('Uova');
