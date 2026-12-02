"""Демо-черновик декларации ИП по подоходному налогу на бланке МНС."""
import io
import re
from base64 import b64encode
from pathlib import Path
from xml.dom import minidom
from zipfile import ZIP_DEFLATED, ZipFile

from .. import clock
from ..errors import ValidationFailed
from ..mock_bank import service
from ..models import Client
from ..seed_hackathon import CLIENTS
from .money import fmt_byn

TEMPLATE = Path(__file__).resolve().parents[1] / "templates" / "by-ip-income-tax-2026.docx"
MEDIA_TYPE = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"


def reporting_period(text: str) -> tuple[int, int]:
    today = clock.today()
    year_match = re.search(r"\b(20\d{2})\b", text)
    year = int(year_match[1]) if year_match else today.year
    quarter = re.search(r"\b([1-4]|iv|iii|ii|i)(?:-й)?\s+квартал\b", text)
    if quarter:
        number = {"i": 1, "ii": 2, "iii": 3, "iv": 4}.get(quarter[1])
        return year, (number or int(quarter[1])) * 3
    if "полугод" in text or "6 меся" in text:
        return year, 6
    if "9 меся" in text or "девять меся" in text:
        return year, 9
    if re.search(r"\bза (?:весь )?(?:20\d{2}\s+)?год\b|\bза 20\d{2}\s*[.!]?$", text):
        return year, 12
    if year < today.year:
        return year, 12
    month = ((today.month - 1) // 3) * 3
    return (year, month) if month else (year - 1, 12)


def render_document(name: str, unp: str, year: int, month: int, notes: list[str]) -> bytes:
    output = io.BytesIO()
    with ZipFile(TEMPLATE) as template, ZipFile(output, "w", ZIP_DEFLATED) as result:
        for member in template.infolist():
            content = template.read(member)
            if member.filename == "word/document.xml":
                doc = minidom.parseString(content)
                paragraphs = doc.getElementsByTagName("w:p")
                # Позиции соответствуют сохранённой редакции официального бланка.
                for index, value in {36: unp, 93: name, 133: str(month), 135: str(year)}.items():
                    nodes = paragraphs[index].getElementsByTagName("w:t")
                    nodes[0].firstChild.data = value
                    for rest in nodes[1:]:
                        rest.firstChild.data = ""
                body = doc.getElementsByTagName("w:body")[0]
                first = body.firstChild
                for index, line in enumerate(notes):
                    paragraph = doc.createElement("w:p")
                    run = doc.createElement("w:r")
                    props = doc.createElement("w:rPr")
                    size = doc.createElement("w:sz")
                    size.setAttribute("w:val", "32" if index == 0 else "24")
                    if index == 0:
                        props.appendChild(doc.createElement("w:b"))
                    props.appendChild(size)
                    run.appendChild(props)
                    node = doc.createElement("w:t")
                    node.appendChild(doc.createTextNode(line))
                    run.appendChild(node)
                    paragraph.appendChild(run)
                    body.insertBefore(paragraph, first)
                page_break = doc.createElement("w:p")
                run = doc.createElement("w:r")
                br = doc.createElement("w:br")
                br.setAttribute("w:type", "page")
                run.appendChild(br)
                page_break.appendChild(run)
                body.insertBefore(page_break, first)
                content = doc.toxml(encoding="UTF-8")
            result.writestr(member, content)
    return output.getvalue()


def prepare(db, client_id: int, year: int, month: int) -> dict[str, str]:
    if year != 2026 or month not in {3, 6, 9, 12}:
        raise ValidationFailed("В RISK доступен бланк за 2026 год. Укажи квартал, полугодие, девять месяцев или год.")
    client = db.get(Client, client_id)
    if client is not None and client.kind == "ip":
        full_name, unp = client.name, client.unp
    elif client is None:
        # Старые демобазы не содержат справочник клиентов. Берём известный демопрофиль по ID.
        demo = next((entry for entry in CLIENTS if entry[0] == client_id), None)
        if demo is None or not demo[1].startswith("Индивидуальный предприниматель "):
            raise ValidationFailed("Для черновика нужен профиль ИП с ФИО и УНП.")
        full_name, unp = demo[1], demo[2]
    else:
        raise ValidationFailed("Этот бланк предназначен для ИП на общем порядке налогообложения.")
    name = full_name.removeprefix("Индивидуальный предприниматель ")
    rows = [row for row in service.ledger_entries(db)
            if row.booked_at.year == year and row.booked_at.month <= month and row.category != "own_transfer"]
    inflow = sum(row.amount_minor for row in rows if row.direction == "in")
    outflow = sum(row.amount_minor for row in rows if row.direction == "out")
    notes = [
        "ДЕМО-ЧЕРНОВИК RISK — ДЛЯ ПРОВЕРКИ",
        "Подоходный налог ИП, Республика Беларусь. Профиль и операции взяты из демобазы RISK.",
        f"Плательщик: {name}. УНП: {unp}. Период: январь — {month:02d}.{year}.",
        f"Справка по доступным банковским операциям: поступления {fmt_byn(inflow)}, списания {fmt_byn(outflow)}.",
        f"Операций в справке: {len(rows)}. На проверке: {sum(row.needs_review for row in rows)}. Внутренние переводы исключены.",
        "Банковские обороты приведены для сверки. Дополните их данными налогового учёта и первичными документами.",
        "Для завершения декларации проверьте режим, инспекцию, ОКЭД, адрес, вычеты, налоговую базу и налог. Эти поля оставлены пустыми.",
        "Источник бланка: МНС Республики Беларусь, приложение 9 к постановлению от 20.01.2026 № 3.",
    ]
    today = clock.today()
    if (year, month) >= (today.year, today.month):
        notes.insert(3, "Отчётный период ещё не завершён.")
    return {
        "filename": f"risk-income-tax-draft-{year}-{month:02d}.docx",
        "title": "Скачать черновик декларации · DOCX",
        "mime_type": MEDIA_TYPE,
        "base64": b64encode(render_document(name, unp, year, month, notes)).decode("ascii"),
    }
