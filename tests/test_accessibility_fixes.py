"""Accessibility regressions found by axe-core 4.10.2 on staging 0afb234."""
from __future__ import annotations

import re
from pathlib import Path

import pytest
from starlette.requests import Request

from qrfacile_app import auth_routes, compliance_ui, legal_pages

ROOT = Path(__file__).resolve().parents[1]


@pytest.mark.parametrize(("path", "render", "title"), [
    ("/legal", legal_pages.legal, "Note legali"),
    ("/privacy", legal_pages.privacy, "Privacy Policy"),
    ("/trust", legal_pages.trust, "Affidabilità e continuità del servizio"),
    ("/cookies", legal_pages.cookies, "Cookie Policy"),
    ("/support", legal_pages.support, "Supporto e assistenza"),
    ("/ai-policy", compliance_ui.ai_policy, "Trasparenza e utilizzo dell’intelligenza artificiale"),
    ("/login", auth_routes.login_get, "Accedi a QRFACILE"),
    ("/forgot-password", auth_routes.forgot_password_get, "Recupero password"),
])
def test_public_page_renders_one_primary_heading(path, render, title):
    request = Request({"type": "http", "method": "GET", "path": path, "headers": [], "query_string": b""})
    html = render(request).body.decode("utf-8")
    headings = re.findall(r"<h1\b[^>]*>(.*?)</h1>", html, re.IGNORECASE | re.DOTALL)
    assert [h.strip() for h in headings] == [title]


def _ratio(fg: str, bg: str) -> float:
    def lum(hex_color: str) -> float:
        h = hex_color.lstrip("#")
        channels = [int(h[i:i + 2], 16) / 255 for i in (0, 2, 4)]
        channels = [c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4 for c in channels]
        return 0.2126 * channels[0] + 0.7152 * channels[1] + 0.0722 * channels[2]

    a, b = lum(fg), lum(bg)
    return (max(a, b) + 0.05) / (min(a, b) + 0.05)


def _css_var(name: str) -> str:
    css = (ROOT / "static" / "app.css").read_text(encoding="utf-8")
    return re.search(rf"--{name}:(#[0-9a-fA-F]{{6}});", css).group(1)


def test_primary_buttons_and_muted_text_meet_wcag_aa_contrast():
    assert _ratio("#ffffff", _css_var("accent")) >= 4.5
    for background in ("#ffffff", "#ecfdf5", "#eff6ff", "#f5f7fb", "#eef3f8"):
        assert _ratio(_css_var("muted"), background) >= 4.5, background


def test_quote_links_are_underlined_without_hover_or_focus():
    from starlette.requests import Request

    from qrfacile_app.pricing_ui import pricing_page
    from qrfacile_app.ui_shell import quote_request_link

    request = Request({"type": "http", "method": "GET", "path": "/pricing", "headers": [], "query_string": b""})
    html = pricing_page(request).body.decode()
    billing_template = (ROOT / "qrfacile_app" / "billing_ui.py").read_text(encoding="utf-8")
    quote_link = quote_request_link()
    assert quote_link.startswith('<a href="/support" style="text-decoration:underline !important;')
    assert quote_link.endswith('>richiedi un preventivo</a>')
    assert quote_link in html
    assert "{quote_request_link()}" in billing_template


def test_white_numbers_on_teal_badges_meet_contrast():
    for name in ("dashboard_ui.py", "guided_flow.py", "wine_compliance_ui.py"):
        source = (ROOT / "qrfacile_app" / name).read_text(encoding="utf-8")
        assert "background:#14b8a6;color:#fff" not in source, name


def _labelled(source: str, field: str) -> bool:
    match = re.search(rf'<(?:input|select|textarea)\b[^>]*\bid="([^"]+)"[^>]*\bname="{field}"', source)
    return bool(match) and f'for="{match.group(1)}"' in source


def test_new_lot_fields_have_programmatic_labels():
    source = (ROOT / "qrfacile_app" / "premium_ui.py").read_text(encoding="utf-8")
    for field in ("wine_master_id", "vintage", "lot", "volume_ml", "alcohol", "qr_duration_years"):
        assert _labelled(source, field), field


def test_nutrition_fields_have_programmatic_labels_and_unique_ids():
    source = (ROOT / "qrfacile_app" / "wine_compliance_ui.py").read_text(encoding="utf-8")
    for field in ("energy_kj", "energy_kcal", "fat", "saturates", "carbs", "sugars", "protein", "salt"):
        assert _labelled(source, field), field
    ids = re.findall(r'\bid="(f-[^"]+)"', source)
    assert len(ids) == len(set(ids))


def test_section_tabs_are_inside_a_tablist():
    from qrfacile_app.wine_compliance_ui import _section_tabs_html

    assert 'role="tablist"' in _section_tabs_html(set())


def test_dashboard_search_fields_are_labelled():
    source = (ROOT / "qrfacile_app" / "dashboard_ui.py").read_text(encoding="utf-8")
    assert 'for="dash-q"' in source and 'id="dash-q"' in source
    assert 'for="dash-work"' in source and 'id="dash-work"' in source


def test_no_customer_form_control_without_an_accessible_name():
    """A visible <label> right before a control must be bound to it.

    Staging 0afb234/a937cc0 had file inputs and a disabled field whose label
    was not associated; many other fields passed axe only thanks to a
    placeholder, which is not a label for assistive technologies.
    """
    pattern = re.compile(
        r'<label(?![^>]*\bfor=)[^>]*>[^<]{1,80}</label>\s*<(?:input|select|textarea)\b([^>]*)>',
        re.S,
    )
    offenders = []
    for path in sorted((ROOT / "qrfacile_app").glob("*.py")):
        if path.name.startswith("admin_"):
            continue
        for match in pattern.finditer(path.read_text(encoding="utf-8")):
            attrs = match.group(1)
            if " id=" not in attrs and "aria-label" not in attrs:
                offenders.append(f"{path.name}: {match.group(0)[:80]}")
    assert offenders == []


def test_image_upload_inputs_are_labelled_per_side():
    source = (ROOT / "qrfacile_app" / "wine_images_ui.py").read_text(encoding="utf-8")
    assert '<label for="image-upload-{esc(kind)}">' in source
    assert 'id="image-upload-{esc(kind)}" type="file"' in source
    compliance = (ROOT / "qrfacile_app" / "wine_compliance_ui.py").read_text(encoding="utf-8")
    # La nota è un testo, non un campo: nessuna etichetta deve puntare a un controllo che non c'è.
    assert 'for="public-theme-note"' not in compliance
    assert '<p class="p" id="public-theme-note">' in compliance


def test_every_customer_form_control_has_an_accessible_name():
    """Broader than the label check: any select/textarea/visible input.

    Staging d7a7d38 still had two unnamed selects in the Studio area
    (mode, recommended_pack). A control passes when it has aria-label /
    aria-labelledby / title, sits inside a <label>, or has an id targeted
    by a for= attribute in the same module.
    """
    control = re.compile(r"<(select|textarea|input)\b([^>]*)>", re.S)
    skip = ("hidden", "submit", "button", "reset", "image")
    offenders = []
    for path in sorted((ROOT / "qrfacile_app").glob("*.py")):
        if path.name.startswith("admin_"):
            continue
        source = path.read_text(encoding="utf-8")
        for match in control.finditer(source):
            tag, attrs = match.groups()
            kind = re.search(r"""type\s*=\s*["']?([a-z]+)""", attrs)
            if tag == "input" and kind and kind.group(1) in skip:
                continue
            if any(token in attrs for token in ("aria-label", "aria-labelledby", "title=")):
                continue
            before = source[: match.start()]
            if before.rfind("<label") > before.rfind("</label>"):
                continue
            ident = re.search(r"""\bid=["']([^"']+)["']""", attrs)
            if ident and (f'for="{ident.group(1)}"' in source or f"for='{ident.group(1)}'" in source):
                continue
            offenders.append(f"{path.name}:{before.count(chr(10)) + 1} <{tag}{attrs[:60]}>")
    assert offenders == []


def test_customer_pages_have_no_inline_fixed_column_grids():
    """WCAG 1.4.10 reflow: inline grid columns override the phone media
    queries. /studio/commissions measured 522-562 px in a 342 px viewport
    (400 % zoom) because of repeat(4,1fr) in a style attribute."""
    fixed = re.compile(
        r'style="[^"]*grid-template-columns:\s*(?:repeat\(\d+,\s*1fr\)|\d*\.?\d*fr\s+\d*\.?\d*fr)'
    )
    offenders = []
    for path in sorted((ROOT / "qrfacile_app").glob("*.py")):
        if path.name.startswith("admin_"):
            continue
        source = path.read_text(encoding="utf-8")
        for match in fixed.finditer(source):
            # Allowed only when the element's class collapses to one column
            # on phones with an !important rule in the same module.
            tag = source[source.rfind("<", 0, match.start()):match.end()]
            classes = re.search(r'class="([^"]+)"', tag)
            collapses = classes and any(
                re.search(
                    rf"\.{re.escape(name)}\s*\{{+\s*grid-template-columns:\s*"
                    r"(?:1fr|minmax\(\s*0\s*,\s*1fr\s*\))\s*!important",
                    source,
                )
                for name in classes.group(1).split()
            )
            if not collapses:
                offenders.append(f"{path.name}: {match.group(0)[:90]}")
    assert offenders == []


def test_studio_commission_labels_are_in_italian():
    source = (ROOT / "qrfacile_app" / "studio_payout_ui.py").read_text(encoding="utf-8")
    for english in ('pill("Maturing")', 'pill("Available"', 'pill("Requested")', 'pill("Paid")'):
        assert english not in source


def test_every_progressbar_has_an_accessible_name():
    offenders = []
    for path in sorted((ROOT / "qrfacile_app").glob("*.py")):
        for match in re.finditer(r"<[^>]*role=['\"]progressbar['\"][^>]*>", path.read_text(encoding="utf-8")):
            if "aria-label" not in match.group(0):
                offenders.append(f"{path.name}: {match.group(0)[:80]}")
    assert offenders == []


def test_wine_page_uses_main_qr_status_for_published_state():
    source = (ROOT / "qrfacile_app" / "wine_hub_ui.py").read_text(encoding="utf-8")
    assert "qi.status AS qr_status" in source
    assert 'main_published = str(wine.get("qr_status") or "").strip().lower() == "attiva"' in source
    assert "is_published = pub_count > 0" not in source
