"""Bounded subprocess for newly uploaded static PDFs only."""

import sys


def check(stream):
    from pypdf import PdfReader
    from pypdf.generic import IndirectObject

    forbidden = {
        "/JS",
        "/JavaScript",
        "/Launch",
        "/EmbeddedFiles",
        "/EmbeddedFile",
        "/Filespec",
        "/FileAttachment",
        "/RichMedia",
        "/Sound",
        "/Movie",
        "/XFA",
        "/AcroForm",
        "/OpenAction",
        "/AA",
        "/SubmitForm",
        "/ImportData",
        "/GoToR",
        "/GoToE",
        "/Rendition",
        "/3D",
        "/RichMediaContent",
        "/EF",
        "/Collection",
    }
    reader = PdfReader(stream, strict=True)
    if reader.is_encrypted or not 1 <= len(reader.pages) <= 500:
        return False
    todo, seen = [reader.trailer], set()
    for _ in range(150000):
        if not todo:
            return True
        item = todo.pop()
        if isinstance(item, IndirectObject):
            key = (item.idnum, item.generation)
            if key not in seen:
                seen.add(key)
                todo.append(item.get_object())
        elif isinstance(item, dict):
            if forbidden.intersection(item.keys()):
                return False
            if item.get("/S") == "/URI" and not str(
                item.get("/URI", "")
            ).lower().startswith(("https://", "mailto:", "tel:")):
                return False
            todo.extend(item.values())
        elif isinstance(item, list):
            todo.extend(item)
        elif isinstance(item, str) and item in forbidden:
            return False
    return False


if __name__ == "__main__":
    if sys.platform == "linux":
        import resource

        resource.setrlimit(resource.RLIMIT_AS, (512 << 20, 512 << 20))
        resource.setrlimit(resource.RLIMIT_CPU, (6, 6))
    sys.exit(0 if check(sys.stdin.buffer) else 1)
