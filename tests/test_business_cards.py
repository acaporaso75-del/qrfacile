import unittest
from unittest.mock import patch
from fastapi import HTTPException
from qrfacile_app.business_card import clean_profile, render_profile, vcard
from qrfacile_app import business_card_ui as ui

class BusinessCardTests(unittest.TestCase):
    def setUp(self):
        self.data={"first_name":"Éva", "last_name":"Rossi", "job_title":"CEO", "company":"Example SRL", "mobile":"+39 333 123 4567","office_phone":"+39 0824 123456","direct_email":"eva@example.com","office_email":"info@example.com","whatsapp":"+39 333 123 4567","website":"https://example.com","description":"Servizi, vino; tecnologia\nNuova riga"}
    def test_vcard(self):
        result=vcard(self.data)
        self.assertIn("FN:Éva Rossi\r\n",result)
        self.assertIn("TEL;TYPE=CELL,VOICE:+393331234567",result)
        self.assertIn("TEL;TYPE=WORK,VOICE:+390824123456",result)
        self.assertIn("EMAIL;TYPE=INTERNET,WORK:info@example.com",result)
        self.assertIn("vino\\; tecnologia\\nNuova riga",result)
        self.assertTrue(result.endswith("END:VCARD\r\n"))
    def test_fold_utf8(self):
        result=vcard({**self.data,"description":"è"*200})
        self.assertTrue(all(len(line.encode("utf-8"))<=75 for line in result.split("\r\n")))
    def test_invalid_urls_emails_phones(self):
        for key,value in (("website","javascript:alert(1)"),("website","https://user:pass@example.com"),("direct_email","foo@example.com\nBCC:evil@example.com"),("mobile","12345")):
            with self.subTest(key=key):
                with self.assertRaises(ValueError): clean_profile({**self.data,key:value})
    def test_html_safe(self):
        html=render_profile({**self.data,"description":"<script>alert(1)</script>"},"/c/demo/contact.vcf")
        self.assertNotIn("<script>",html)
        self.assertIn("&lt;script&gt;",html)
        self.assertIn("https://wa.me/393331234567",html)
        self.assertIn("Salva in rubrica",html)
    def test_optional_fields(self):
        html=render_profile({"first_name":"A","last_name":"B"},"/c/demo/contact.vcf")
        self.assertNotIn("WhatsApp", html)
        self.assertNotIn("Telefono ufficio",html)
    def test_disabled_pilot_public_and_private(self):
        with patch.dict("os.environ",{"QRFACILE_VCARD_PILOT":"0"}):
            self.assertFalse(ui.enabled())
            for call in (lambda: ui.public_card("a"*24),lambda: ui.public_vcf("a"*24),lambda: ui.owner(None)):
                with self.assertRaises(HTTPException) as err: call()
                self.assertEqual(err.exception.status_code,404)
    def test_management_requires_explicit_csrf_secret(self):
        with patch.dict("os.environ", {"QRFACILE_VCARD_PILOT": "1", "CSRF_SECRET": "", "SESSION_SECRET": ""}):
            with self.assertRaises(HTTPException) as err:
                ui.owner(None)
        self.assertEqual(err.exception.status_code, 503)

    def test_public_page_uses_published_snapshot(self):
        with patch.dict("os.environ",{"QRFACILE_VCARD_PILOT":"1"}), patch.object(ui,"card_row",return_value={"published":self.data,"draft":{**self.data,"first_name":"UNPUBLISHED"}}):
            response=ui.public_card("a"*24)
            self.assertNotIn("UNPUBLISHED",response.body.decode())
            self.assertEqual(response.headers["cache-control"],"no-store")
    def test_missing_name(self):
        with self.assertRaises(ValueError): clean_profile({"first_name":"A"})
if __name__=="__main__": unittest.main()
