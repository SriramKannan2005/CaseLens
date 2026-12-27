"""Small made-up PDFs for tests. They are not real sources."""


def pdf_bytes(pages, labels=None):
    """pages: a list of texts; lines are split on newlines. "" is a page with no text.

    labels: a printed page label style, such as "r" for i, ii, iii.
    """
    objects = [None, None, b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica"
                           b" /Encoding /WinAnsiEncoding >>"]
    kids = []
    for text in pages:
        lines = [line.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
                 for line in text.split("\n")] if text else []
        content = ("BT /F1 12 Tf 14 TL 50 750 Td "
                   + " ".join(f"({line}) Tj T*" for line in lines) + " ET").encode("cp1252")
        objects.append(b"<< /Length %d >>\nstream\n%s\nendstream" % (len(content), content))
        objects.append(b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents %d 0 R"
                       b" /Resources << /Font << /F1 3 0 R >> >> >>" % len(objects))
        kids.append(b"%d 0 R" % len(objects))
    style = b" /PageLabels << /Nums [0 << /S /%s >>] >>" % labels.encode() if labels else b""
    objects[0] = b"<< /Type /Catalog /Pages 2 0 R%s >>" % style
    objects[1] = b"<< /Type /Pages /Kids [%s] /Count %d >>" % (b" ".join(kids), len(kids))
    out, places = b"%PDF-1.4\n", []
    for number, body in enumerate(objects, start=1):
        places.append(len(out))
        out += b"%d 0 obj\n%s\nendobj\n" % (number, body)
    table = b"".join(b"%010d 00000 n \n" % place for place in places)
    return out + (b"xref\n0 %d\n0000000000 65535 f \n%strailer\n<< /Size %d /Root 1 0 R >>\n"
                  b"startxref\n%d\n%%%%EOF\n" % (len(objects) + 1, table, len(objects) + 1,
                                                len(out)))
