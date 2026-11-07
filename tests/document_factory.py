"""Small, deterministic synthetic documents; no external files or model access."""

from io import BytesIO
from struct import pack, unpack

from docx import Document
from PIL import Image, ImageDraw, ImageFont
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.pdfgen import canvas
from reportlab.platypus import Table, TableStyle


def docx_bytes(
    body: str = "Política de vacaciones: veinte días.", *, nested: bool = False
) -> bytes:
    document = Document()
    document.add_heading("Recursos humanos", 1)
    document.add_paragraph(body)
    table = document.add_table(rows=2, cols=2)
    for cell, value in zip(
        table._cells, ["Concepto", "Valor", "Vacaciones", "20 días"], strict=True
    ):
        cell.text = value
    if nested:
        table.cell(0, 0).add_table(rows=1, cols=1)
    document.add_paragraph("Referencia: manual interno, sección 2.")
    output = BytesIO()
    document.save(output)
    return output.getvalue()


def pdf_bytes(*, blank: bool = False, password: str | None = None, pages: int = 2) -> bytes:
    output = BytesIO()
    pdf = canvas.Canvas(output, pagesize=A4, invariant=True, encrypt=password)
    for number in range(pages):
        if not blank:
            pdf.drawString(50, 790, f"Manual interno - página {number + 1}")
            table = Table([["Concepto", "Valor"], ["Vacaciones", "20 días"]], colWidths=[180, 180])
            table.setStyle(TableStyle([("GRID", (0, 0), (-1, -1), 1, colors.black)]))
            table.wrapOn(pdf, 360, 100)
            table.drawOn(pdf, 50, 650)
            pdf.drawString(50, 600, "Referencia: sección 2 del manual.")
        pdf.showPage()
    pdf.save()
    return output.getvalue()


def scanned_image() -> Image.Image:
    image = Image.new("RGB", (1400, 1800), "white")
    draw = ImageDraw.Draw(image)
    font = ImageFont.load_default(size=48)
    for index, line in enumerate(
        (
            "MANUAL DE EMPRESA",
            "Vacaciones: veinte dias al ano.",
            "Remote work policy: two days per week.",
        )
    ):
        draw.text((90, 180 + index * 100), line, font=font, fill="black")
    return image


def scanned_pdf() -> bytes:
    output = BytesIO()
    with scanned_image() as image:
        image.save(output, format="PDF", resolution=150)
    return output.getvalue()


def metafile_bytes(*, enhanced: bool) -> bytes:
    """Minimal empty Windows vector illustrations with a header and end-of-file record."""
    if enhanced:
        header = pack(
            "<II4i4iIIIIHHIII2i2i",
            1,
            88,
            0,
            0,
            20,
            20,
            0,
            0,
            529,
            529,
            0x464D4520,
            0x10000,
            108,
            2,
            1,
            0,
            0,
            0,
            0,
            1920,
            1080,
            508,
            285,
        )
        return header + pack("<IIIII", 14, 20, 0, 16, 20)
    placeable = pack("<IH4hHI", 0x9AC6CDD7, 0, 0, 0, 20, 20, 1440, 0)
    checksum = 0
    for word in unpack("<10H", placeable):
        checksum ^= word
    return (
        placeable
        + pack("<H", checksum)
        + pack("<HHHIHIH", 1, 9, 0x300, 12, 0, 3, 0)
        + pack("<IH", 3, 0)
    )
