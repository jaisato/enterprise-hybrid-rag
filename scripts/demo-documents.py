"""Create original synthetic demo files; never overwrite an existing directory."""

import argparse
from pathlib import Path

from docx import Document
from PIL import Image, ImageDraw, ImageFont
from reportlab.lib.utils import ImageReader
from reportlab.pdfgen.canvas import Canvas


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    output = parser.parse_args().directory
    output.mkdir(parents=True, exist_ok=False)
    for version, days in ((1, 20), (2, 25)):
        document = Document()
        document.add_heading("Manual de vacaciones — empresa ficticia", 0)
        document.add_heading("Vacaciones anuales", 1)
        document.add_paragraph(f"Las vacaciones anuales son {days} días laborables.")
        document.add_paragraph("Las solicitudes se presentan en el portal interno.")
        document.save(output / f"vacaciones-v{version}.docx")
    document = Document()
    document.add_heading("Procedimiento reservado — empresa ficticia", 0)
    document.add_paragraph("El código de proyecto sintético es NÁCAR-42.")
    document.save(output / "reservado.docx")
    # Image-only PDF: extraction must actually use OCR, with no hidden text layer.
    scan = Image.new("RGB", (1654, 2339), "white")
    draw = ImageDraw.Draw(scan)
    font = ImageFont.load_default(size=36)
    for row, line in enumerate(
        (
            "INVENTARIO DE LA EMPRESA FICTICIA",
            "El inventario se revisa cada lunes.",
            "El responsable es el equipo de operaciones.",
            "Documento sintético para demostrar OCR.",
        )
    ):
        draw.text((100, 180 + row * 90), line, fill="black", font=font)
    pdf = Canvas(str(output / "inventario-escaneado.pdf"), pagesize=(595, 842))
    pdf.drawImage(ImageReader(scan), 0, 0, width=595, height=842)
    pdf.save()
    print(f"Created four synthetic demo files in {output}")


if __name__ == "__main__":
    main()
