"""Offline Linux document worker. Receives synthetic or user data exclusively by pipe."""
import csv
import io
import json
import os
from pathlib import Path
import re
import subprocess
import sys


class InvalidImage(ValueError):
    pass


def recognize(data):
    from PIL import Image, ImageOps

    try:
        with Image.open(io.BytesIO(data), formats=("JPEG", "PNG")) as image:
            width, height = image.size
            if not width or not height or width * height > 24_000_000 or getattr(image, "n_frames", 1) != 1:
                raise InvalidImage
            normalized = ImageOps.exif_transpose(image)
            normalized.thumbnail((3072, 3072))
            rgba = normalized.convert("RGBA")
            clean = Image.new("RGB", rgba.size, "white")
            clean.paste(rgba, mask=rgba.getchannel("A"))
            png = io.BytesIO()
            clean.save(png, "PNG")
    except (OSError, ValueError, Image.DecompressionBombError, SyntaxError):
        raise InvalidImage from None
    lines = _ocr_lines(png.getvalue(), "rus+eng+bel+pol", 21)
    if any(_missing_total_code(line["text"]) for line in lines):
        try:
            _recover_total_codes(lines, _ocr_lines(png.getvalue(), "eng", 21))
        except (OSError, subprocess.SubprocessError, ValueError, KeyError):
            # The first result remains available for manual correction.
            pass
    return [{"text": line["text"], "confidence": line["confidence"]} for line in lines]


_CODE = r"BYN|RUB|USD|EUR|PLN"
_TOTAL_CODE = re.compile(
    r"((?:итого|к оплате|сумма чека|total|amount due|razem|suma)\b\s*[:=]?\s*)"
    r"([0-9][0-9 .,]*)\s+([^\s]{3})$", re.I
)
_EN_CODE = re.compile(r"(?<![0-9])([0-9][0-9 .,]*)\s+(" + _CODE + r")$", re.I)


def _missing_total_code(value):
    match = _TOTAL_CODE.fullmatch(value)
    return match if match and not re.fullmatch(_CODE, match[3], re.I) else None


def _recover_total_codes(lines, english_lines):
    for line in lines:
        match = _missing_total_code(line["text"])
        if not match:
            continue
        candidates = set()
        for other in english_lines:
            height = min(line["bottom"] - line["top"], other["bottom"] - other["top"])
            overlap = min(line["bottom"], other["bottom"]) - max(line["top"], other["top"])
            width = min(line["right"] - line["left"], other["right"] - other["left"])
            shared_width = min(line["right"], other["right"]) - max(line["left"], other["left"])
            found = _EN_CODE.search(other["text"])
            if (height > 0 and overlap >= 0.6 * height and width > 0 and shared_width >= 0.7 * width
                    and found and match[2].strip() == found[1].strip()):
                candidates.add(found[2].upper())
        if len(candidates) == 1:
            line["text"] = match[1] + match[2].strip() + " " + next(iter(candidates))
            line["confidence"] = min(line["confidence"], 0.74)  # Recovered fields require review.


def _ocr_lines(png, languages, timeout):
    result = subprocess.run(
        # Select TSV directly: a separate model directory may not include
        # the named "tsv" config file from the system package.
        ["/usr/bin/tesseract", "stdin", "stdout", "-l", languages, "--psm", "6", "-c", "tessedit_create_tsv=1"],
        input=png, check=True, timeout=timeout, stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL, env={**os.environ, "OMP_THREAD_LIMIT": "1"},
    )
    groups = {}
    for row in csv.DictReader(io.StringIO(result.stdout.decode()), delimiter="\t", quoting=csv.QUOTE_NONE):
        if row["level"] != "5" or not (row.get("text") or "").strip():
            continue
        key = tuple(row[k] for k in ("page_num", "block_num", "par_num", "line_num"))
        if key not in groups and len(groups) == 600:
            break
        top = int(row["top"])
        left = int(row["left"])
        groups.setdefault(key, []).append(
            (row["text"], max(0, min(100, float(row["conf"]))) / 100, top, top + int(row["height"]), left, left + int(row["width"]))
        )
    return [{"text": " ".join(word[0] for word in line)[:350], "confidence": min(word[1] for word in line),
             "top": min(word[2] for word in line), "bottom": max(word[3] for word in line),
             "left": min(word[4] for word in line), "right": max(word[5] for word in line)}
            for line in groups.values()]


def render(quote):
    from xml.sax.saxutils import escape

    from reportlab.lib import colors
    from reportlab.lib.enums import TA_RIGHT
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont
    from reportlab.platypus import KeepTogether, LongTable, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

    fonts = Path("/usr/share/fonts/truetype/dejavu")
    pdfmetrics.registerFont(TTFont("Quote", str(fonts / "DejaVuSans.ttf")))
    pdfmetrics.registerFont(TTFont("QuoteBold", str(fonts / "DejaVuSans-Bold.ttf")))
    ink, accent = colors.HexColor("#122933"), colors.HexColor("#005f57")
    white = colors.white
    output = io.BytesIO()
    doc = SimpleDocTemplate(output, pagesize=A4, leftMargin=40, rightMargin=40,
                            topMargin=58, bottomMargin=50, title="Смета", author="Jarvis")
    normal = ParagraphStyle("quote", fontName="Quote", fontSize=10, leading=14, textColor=ink)
    numeric = ParagraphStyle("numeric", parent=normal, alignment=TA_RIGHT)
    header = ParagraphStyle("header", parent=normal, fontName="QuoteBold", textColor=white)
    number_header = ParagraphStyle("numberHeader", parent=header, alignment=TA_RIGHT)
    total = ParagraphStyle("total", parent=header, fontSize=14, leading=19)
    amount = ParagraphStyle("amount", parent=total, alignment=TA_RIGHT)
    def cell(value, style=normal):
        return Paragraph(escape(str(value)), style)

    widths = [195, 96, 104, doc.width - 395]
    rows = [[cell(label, header if i == 0 else number_header)
             for i, label in enumerate(("Работы и материалы", "Кол-во", "Цена", "Сумма"))]]
    rows.extend([cell(item["name"]), *(cell(item[key], numeric) for key in ("quantity", "price", "total"))]
                for item in quote["items"])
    table = LongTable(rows, colWidths=widths, repeatRows=1)
    table.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, 0), ink),
                               ("VALIGN", (0, 0), (-1, -1), "TOP"),
                               ("TOPPADDING", (0, 0), (-1, -1), 8),
                               ("BOTTOMPADDING", (0, 0), (-1, -1), 8),
                               ("LINEBELOW", (0, 1), (-1, -1), 0.5, colors.HexColor("#d6e0e3"))]))
    summary = Table([[cell("Итого", total), cell(quote["total"] + " " + quote["currency"], amount)]],
                    colWidths=[195, doc.width - 195])
    summary.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, -1), accent),
                                 ("TOPPADDING", (0, 0), (-1, -1), 11),
                                 ("BOTTOMPADDING", (0, 0), (-1, -1), 11)]))
    story = []
    if quote["client"]:
        story += [cell("Заказчик: " + quote["client"]), Spacer(1, 14)]
    story += [table, KeepTogether([Spacer(1, 18), summary])]

    def page(canvas, current):
        canvas.setFillColor(ink)
        canvas.setFont("QuoteBold", 23)
        canvas.drawString(40, A4[1] - 41, "Смета")
        canvas.setFillColor(accent)
        canvas.setFont("QuoteBold", 11)
        canvas.drawRightString(A4[0] - 40, A4[1] - 41, "Валюта: " + quote["currency"])
        canvas.setFont("Quote", 9)
        canvas.drawRightString(A4[0] - 40, 31, f"Смета / {current.page}")

    doc.build(story, onFirstPage=page, onLaterPages=page)
    return output.getvalue()


if __name__ == "__main__":
    try:
        payload = sys.stdin.buffer.read()
        if sys.argv[1] == "ocr":
            result = json.dumps(recognize(payload), ensure_ascii=False).encode()
        elif sys.argv[1] == "pdf":
            result = render(json.loads(payload))
        else:
            sys.exit(1)
        sys.stdout.buffer.write(result)
    except InvalidImage:
        sys.exit(2)
    except Exception:
        # Never send document contents, subprocess output or exceptions to application logs.
        sys.exit(1)
