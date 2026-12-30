"""Regression cases for Italian VAT copied from documents and mobile apps."""
import pytest
from fastapi import HTTPException

from qrfacile_app.annual_packages import checked_italian_vat, italian_vat_is_well_formed
from qrfacile_app.services.billing_profile import normalize_billing_profile
from qrfacile_app.winery_register_routes import registration_fiscal_fields


@pytest.mark.parametrize("value", [
    "01234567897", "IT01234567897", "it 012 345 678 97",
    "\ufeffI\u200bT\u00a001234\u200e567897\u2060", "01234\u00ad567897",
    "\t0123\u200c456\u200d7897\u200f\n",
])
def test_vat_paste(value):
    assert italian_vat_is_well_formed(value)
    assert checked_italian_vat(value) == "01234567897"
    profile = registration_fiscal_fields(
        name="QA", vat=value, sdi="ABC1234", city="Test", billing_cap="82100",
        province="BN", billing_address="Via Test 1",
    )
    assert profile["vat"] == "01234567897"
    company = normalize_billing_profile(dict(
        name="QA", country="IT", customer_type="company", vat_number=value, sdi="ABC1234",
    ))
    assert company["vat_number"] == profile["vat"]


@pytest.mark.parametrize("value,fragment", [
    ("1234567897", "10 cifre"), ("012345678970", "12 cifre"),
    ("IT12345678901", "controllo finale"), ("00000000000", "controllo finale"),
    ("ITIT01234567897", "solo le 11"), ("0123456789²", "solo le 11"),
    ("01234-567897", "solo le 11"), ("IT0123456789O", "solo le 11"),
    ("01234567897" + " " * 200 + "1", "12 cifre"),
])
def test_invalid_vat_is_not_repaired(value, fragment):
    assert not italian_vat_is_well_formed(value)
    with pytest.raises(HTTPException) as exc:
        checked_italian_vat(value)
    assert exc.value.status_code == 422 and fragment in exc.value.detail
    with pytest.raises(HTTPException):
        normalize_billing_profile(dict(
            name="QA", country="IT", customer_type="company", vat_number=value, sdi="ABC1234",
        ))


def test_invisible_paste_keeps_empty_profile_optional():
    assert registration_fiscal_fields(name="QA", vat="\u200b")["vat"] == ""
