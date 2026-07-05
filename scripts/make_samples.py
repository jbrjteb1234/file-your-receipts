"""Generates the committed fixtures in samples/ — five varied fake receipts
and invoices (all businesses fictional): a clean PDF invoice, a JPG cafe
receipt, a PNG trade-counter receipt, a plain-text parking receipt, and one
deliberately awkward PDF (a scribbled cash-payment note with an ambiguous
date) to exercise low-confidence extraction.

Dev-only: the images need Pillow (pip install pillow). Outputs are committed,
so end users never run this. Usage: python scripts/make_samples.py
"""

from pathlib import Path

SAMPLES = Path(__file__).resolve().parents[1] / "samples"

# --- zero-dependency PDF builder (positioned text runs) ---------------------

FONTS = {"F1": "Helvetica", "F2": "Helvetica-Bold", "F3": "Courier-Oblique"}


def _escape(text: str) -> str:
    return text.replace("\\", r"\\").replace("(", r"\(").replace(")", r"\)")


def build_pdf(runs: list[tuple[str, int, int, int, str]]) -> bytes:
    """runs: (font key, size, x, y, text) with y measured from the page bottom."""
    stream = ""
    for font, size, x, y, text in runs:
        stream += f"BT /{font} {size} Tf {x} {y} Td ({_escape(text)}) Tj ET\n"
    stream_bytes = stream.encode("latin-1", errors="replace")

    font_objs = [
        f"<< /Type /Font /Subtype /Type1 /BaseFont /{name} >>".encode()
        for name in FONTS.values()
    ]
    font_refs = " ".join(f"/{key} {5 + i} 0 R" for i, key in enumerate(FONTS))
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] "
        + f"/Resources << /Font << {font_refs} >> >> /Contents 4 0 R >>".encode(),
        b"<< /Length %d >>\nstream\n%s\nendstream" % (len(stream_bytes), stream_bytes),
        *font_objs,
    ]

    out = bytearray(b"%PDF-1.4\n")
    offsets = []
    for i, obj in enumerate(objects, start=1):
        offsets.append(len(out))
        out += f"{i} 0 obj\n".encode() + obj + b"\nendobj\n"
    xref_pos = len(out)
    out += f"xref\n0 {len(objects) + 1}\n".encode()
    out += b"0000000000 65535 f \n"
    for offset in offsets:
        out += f"{offset:010} 00000 n \n".encode()
    out += (
        f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\n"
        f"startxref\n{xref_pos}\n%%EOF"
    ).encode()
    return bytes(out)


def invoice_pdf() -> bytes:
    runs = [
        ("F2", 16, 72, 780, "KEMBLEFORD CONSULTING LTD"),
        ("F1", 10, 72, 762, "14 Priory Gate, Reading RG1 4QD"),
        ("F1", 10, 72, 748, "VAT Reg: GB 312 4477 21"),
        ("F2", 14, 72, 700, "INVOICE"),
        ("F1", 11, 72, 676, "Invoice number: INV-2041"),
        ("F1", 11, 72, 660, "Date: 12 June 2026"),
        ("F1", 11, 72, 644, "For: Website copy review and tone-of-voice guidelines"),
        ("F1", 11, 72, 590, "Professional services rendered"),
        ("F1", 11, 440, 590, "400.00"),
        ("F1", 11, 72, 570, "VAT @ 20%"),
        ("F1", 11, 440, 570, "80.00"),
        ("F2", 12, 72, 540, "TOTAL DUE"),
        ("F2", 12, 420, 540, "GBP 480.00"),
        ("F1", 9, 72, 480, "Payment terms: 14 days from invoice date."),
        ("F1", 9, 72, 466, "Bank: sort 20-45-11, account 55532211 (Kembleford Consulting Ltd)"),
    ]
    return build_pdf(runs)


def awkward_note_pdf() -> bytes:
    # A photographed-note stand-in: sparse, informal, ambiguous date, cash, no
    # reference. Extraction should succeed with LOW confidence on date/category.
    runs = [
        ("F3", 16, 150, 700, "paid Dave - window cleaning"),
        ("F3", 20, 180, 640, "£30 cash ??"),
        ("F3", 13, 120, 570, "think it was last week of June"),
        ("F3", 13, 160, 545, "(the 26th? maybe the 27th)"),
        ("F3", 13, 150, 480, "no receipt given"),
    ]
    return build_pdf(runs)


# --- image receipts (Pillow, dev-only) ---------------------------------------


def receipt_image(lines: list[tuple[str, str]], width: int = 460):
    """lines: (style, text) where style is 'h' header, 'b' bold-ish, '' normal."""
    from PIL import Image, ImageDraw, ImageFont

    sizes = {"h": 26, "b": 22, "": 20}
    pad, spacing = 28, 9
    height = pad * 2 + sum(sizes[s] + spacing for s, _ in lines)
    img = Image.new("RGB", (width, height), (247, 244, 238))
    draw = ImageDraw.Draw(img)
    y = pad
    for style, text in lines:
        size = sizes[style]
        font = ImageFont.load_default(size=size)
        x = pad
        if style == "h":
            x = max(pad, (width - draw.textlength(text, font=font)) // 2)
        draw.text((x, y), text, fill=(25, 22, 20), font=font)
        y += size + spacing
    return img


CAFE_LINES = [
    ("h", "THE COPPER KETTLE"),
    ("", "12 Bridge Street, Henley-on-Thames"),
    ("", "--------------------------------"),
    ("", "28/06/2026  11:42          Tbl 4"),
    ("", ""),
    ("", "1  Flat White             3.40"),
    ("", "1  Cheese Toastie         6.50"),
    ("", "1  Sparkling Water        2.50"),
    ("", "--------------------------------"),
    ("b", "TOTAL                    12.40"),
    ("", "CASH                     15.00"),
    ("", "CHANGE                    2.60"),
    ("", ""),
    ("", "VAT included where applicable"),
    ("", "Thank you - see you again soon!"),
]

TRADE_LINES = [
    ("h", "BRACKNELL TRADE SUPPLIES LTD"),
    ("", "Unit 9, Longshot Industrial Estate"),
    ("", "Tel 01344 555012  VAT GB 855 2201 34"),
    ("", "------------------------------------"),
    ("b", "RECEIPT No. 004512"),
    ("", "Date: 03.07.2026            Till 2"),
    ("", ""),
    ("", "M6 bolt pack x4              7.60"),
    ("", "Angle brackets x10          12.50"),
    ("", "Wood filler 500ml            6.80"),
    ("", "Silicone sealant x2         14.10"),
    ("", "Brass hinge set              8.10"),
    ("", "------------------------------------"),
    ("", "Subtotal                    49.10"),
    ("", "VAT @ 20%                    9.82"),
    ("b", "TOTAL                       58.92"),
    ("", "Card: VISA ****4482"),
]

PARKING_TXT = """From: receipts@parkeasy.example.com
Subject: Your ParkEasy parking receipt

Thanks for parking with ParkEasy.

Session reference: PE-88231
Location: Castle Street Car Park, Guildford
Date: 1 July 2026, 09:14 - 17:42
Tariff: All day
Amount charged: GBP 4.50 (includes VAT of GBP 0.75)
Payment: Visa ending 4482

ParkEasy Ltd - VAT GB 118 5523 90
This is an automated receipt; replies are not monitored.
"""


if __name__ == "__main__":
    SAMPLES.mkdir(exist_ok=True)
    (SAMPLES / "invoice_kembleford.pdf").write_bytes(invoice_pdf())
    (SAMPLES / "note_window_cleaner.pdf").write_bytes(awkward_note_pdf())
    (SAMPLES / "parking_parkeasy.txt").write_text(PARKING_TXT, encoding="utf-8")
    receipt_image(CAFE_LINES).save(SAMPLES / "receipt_copper_kettle.jpg", quality=90)
    receipt_image(TRADE_LINES).save(SAMPLES / "receipt_bracknell_trade.png")
    for f in sorted(SAMPLES.iterdir()):
        print(f"wrote {f.name} ({f.stat().st_size} bytes)")
