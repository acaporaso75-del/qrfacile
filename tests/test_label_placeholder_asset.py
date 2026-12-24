from pathlib import Path
from xml.etree import ElementTree


def test_empty_wine_label_has_local_accessible_asset():
    path = Path(__file__).resolve().parents[1] / "static/img/placeholder_label.svg"
    root = ElementTree.parse(path).getroot()
    ns = "{http://www.w3.org/2000/svg}"
    assert root.tag == ns + "svg"
    title = root.find(ns + "title")
    assert title is not None and title.text and title.get("id") == root.get("aria-labelledby")
    assert all(node.tag in {ns + tag for tag in ("svg", "title", "g", "path", "circle", "rect")}
               for node in root.iter())
