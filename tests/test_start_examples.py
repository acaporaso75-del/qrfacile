from html.parser import HTMLParser
from qrfacile_app.start_ui import _tile, VERTICALS


class Controls(HTMLParser):
    def __init__(self):
        super().__init__()
        self.buttons = []
        self.previews = 0
        self.in_button = False

    def handle_starttag(self, tag, attrs):
        if tag == "button":
            self.buttons.append(dict(attrs))
            self.in_button = True
        if tag == "summary":
            assert not self.in_button
            self.previews += 1
        assert tag not in {"a", "script", "input", "img", "form"}

    def handle_endtag(self, tag):
        if tag == "button":
            self.in_button = False


def test_examples_are_separate_from_actions():
    for key in ["marketing", "vcard", "link"] + [v[0] for v in VERTICALS]:
        controls = Controls()
        controls.feed(_tile(key, "Test", "Test", ""))
        assert controls.previews == 1
        assert len(controls.buttons) == 1
        button = controls.buttons[0]
        assert (button["type"], button["name"], button["value"]) == ("submit", "mode", key)
        assert "<details" not in _tile(key, "Test", "Test", "", disabled=True)


def test_no_examples_on_wine_or_admin():
    for key in ("dashboard", "wine_activate", "admin_stats", "admin_payouts"):
        assert "<details" not in _tile(key, "Test", "Test", "")
