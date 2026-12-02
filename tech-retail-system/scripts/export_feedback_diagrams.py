"""Add an editable avatar/feedback module to the original diagram exports.

Original JPGs stay untouched. New model fields come from Django metadata.
Produces standalone SVGs and two-page draw.io files; does not modify database data.
"""

import base64
import html
import os
from pathlib import Path
import sys
import xml.etree.ElementTree as ET

BASE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BASE / "be"))
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
import django

django.setup()
from django.apps import apps
from django.db import connection

BOXES = [
    ("user", "UserAccount", "accounts_user", 40, 40, 320, 130),
    ("product", "Product", "products_product", 920, 40, 320, 130),
    ("order", "Order", "orders_order", 1700, 40, 320, 130),
    ("avatar", "UserAvatar", "accounts_useravatar", 40, 360, 340, 220),
    ("feedback", "ProductFeedback", "products_productfeedback", 700, 350, 540, 430),
    ("photo", "FeedbackPhoto", "products_feedbackphoto", 1540, 290, 380, 180),
    ("reply", "FeedbackReply", "products_feedbackreply", 1540, 610, 460, 300),
    ("vote", "FeedbackVote", "products_feedbackvote", 650, 1010, 400, 200),
    ("report", "FeedbackReport", "products_feedbackreport", 1340, 1050, 460, 240),
]
MODELS = {
    name: apps.get_model("accounts" if name == "UserAvatar" else "products", name)
    for name in [
        "UserAvatar",
        "ProductFeedback",
        "FeedbackPhoto",
        "FeedbackReply",
        "FeedbackVote",
        "FeedbackReport",
    ]
}
EDGES = [
    ("user", "avatar", "1 — avatar — 0..1", [(200, 170), (200, 360)], (215, 275)),
    (
        "user",
        "feedback",
        "1 — author — 0..*",
        [(360, 100), (560, 100), (560, 450), (700, 450)],
        (570, 300),
    ),
    (
        "product",
        "feedback",
        "1 — product — 0..*",
        [(1080, 150), (1080, 250), (970, 250), (970, 350)],
        (1100, 220),
    ),
    (
        "order",
        "feedback",
        "0..1 — verified_order — 0..*",
        [(1700, 100), (1330, 100), (1330, 450), (1240, 450)],
        (1340, 180),
    ),
    (
        "feedback",
        "photo",
        "1 — photos — 0..*",
        [(1240, 400), (1390, 400), (1390, 380), (1540, 380)],
        (1370, 350),
    ),
    ("feedback", "reply", "1 — replies — 0..*", [(1240, 650), (1540, 650)], (1280, 625)),
    ("feedback", "vote", "1 — votes — 0..*", [(900, 780), (900, 1010)], (915, 920)),
    (
        "feedback",
        "report",
        "1 — reports — 0..*",
        [(1240, 720), (1300, 720), (1300, 1140), (1340, 1140)],
        (1320, 1000),
    ),
    (
        "user",
        "reply",
        "1 — author — 0..*",
        [(200, 170), (200, 230), (2140, 230), (2140, 740), (2000, 740)],
        (1770, 210),
    ),
    (
        "user",
        "vote",
        "1 — user — 0..*",
        [(200, 170), (450, 170), (450, 1110), (650, 1110)],
        (465, 960),
    ),
    (
        "user",
        "report",
        "1 — user — 0..*",
        [(200, 170), (400, 170), (400, 1320), (1570, 1320), (1570, 1290)],
        (1080, 1345),
    ),
]
NOTES = [
    "Existing references: UserAccount = accounts.User; Product = products.Product; Order = orders.Order.",
    "REVIEW: rating 1..5 + verified order (COMPLETED/PAID); one review per account/product via unique review_identity.",
    "QUESTION: rating, verified_order, review_identity are NULL. Status: PENDING / APPROVED / HIDDEN.",
    "Vote/report: UNIQUE(feedback_id, user_id). Avatar: UNIQUE(user_id). Photos: maximum 5 per review (service rule).",
    "Original JPG is preserved. Added entities and relations are editable in the draw.io source; fields match Django models.",
]


def fields(name, entity):
    if name not in MODELS:
        return [
            "Existing entity / reference",
            "See original diagram" if not entity else "PK id BIGINT",
        ]
    rows = []
    for field in MODELS[name]._meta.local_fields:
        if entity:
            key = "PK " if field.primary_key else "FK " if field.is_relation else ""
            suffix = " UNIQUE" if field.unique and not field.primary_key else ""
            suffix += " NULL" if field.null else " NOT NULL"
            rows.append(f"{key}{field.column}: {field.db_type(connection)}{suffix}")
        else:
            kind = field.get_internal_type()
            typ = {
                "BigAutoField": "int",
                "CharField": "str",
                "BinaryField": "bytes",
                "UUIDField": "UUID",
                "DateTimeField": "datetime",
                "PositiveSmallIntegerField": "int",
                "BooleanField": "bool",
            }.get(kind, kind)
            if field.is_relation:
                typ = (
                    "UserAccount"
                    if field.related_model.__name__ == "User"
                    else field.related_model.__name__
                )
            rows.append(f"{field.name}: {typ}" + (" [optional]" if field.null else ""))
    return rows


def module_svg(entity):
    color = "#f2bb87" if entity else "#7bc8df"
    fragments = []
    for _, _, label, points, position in EDGES:
        path = " ".join(f"{x},{y}" for x, y in points)
        fragments.append(
            f'<polyline points="{path}" fill="none" stroke="#41616b" stroke-width="2"/>'
        )
        x, y = position
        fragments.append(
            f'<text x="{x}" y="{y}" font-size="16" stroke="white" stroke-width="5" paint-order="stroke">{html.escape(label)}</text>'
        )
    for _, name, table, x, y, w, h in BOXES:
        fragments.append(
            f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="5" fill="white" stroke="#3f555d" stroke-width="2"/>'
        )
        fragments.append(
            f'<path d="M{x} {y + 60}h{w}" stroke="#3f555d"/><rect x="{x + 1}" y="{y + 1}" width="{w - 2}" height="58" fill="{color}"/>'
        )
        heading = table if entity else name
        fragments.append(
            f'<text x="{x + 12}" y="{y + 26}" font-size="20" font-weight="bold">{html.escape(heading)}</text>'
        )
        fragments.append(
            f'<text x="{x + 12}" y="{y + 48}" font-size="14">{html.escape(name if entity else table)}</text>'
        )
        for index, line in enumerate(fields(name, entity)):
            fragments.append(
                f'<text x="{x + 12}" y="{y + 86 + index * 25}" font-size="16">{html.escape(line)}</text>'
            )
    for index, note in enumerate(NOTES):
        fragments.append(
            f'<text x="40" y="{1400 + index * 27}" font-size="17">{html.escape(note)}</text>'
        )
    return "\n".join(fragments)


def drawio_page(parent, title, entity, original=None):
    page = ET.SubElement(parent, "diagram", name=title)
    graph = ET.SubElement(
        page, "mxGraphModel", page="0", grid="1", gridSize="10", pageWidth="4000", pageHeight="3200"
    )
    root = ET.SubElement(graph, "root")
    ET.SubElement(root, "mxCell", id="0")
    ET.SubElement(root, "mxCell", id="1", parent="0")
    ox, oy = (1320, 80) if original and not entity else (720, 1300) if original else (0, 0)
    if original:
        path, width, height = original
        cell = ET.SubElement(
            root,
            "mxCell",
            id="original",
            value="",
            vertex="1",
            parent="1",
            style="shape=image;imageAspect=0;editable=0;movable=0;resizable=0;image=data:image/jpeg,"
            + base64.b64encode(path.read_bytes()).decode()
            + ";",
        )
        ET.SubElement(
            cell,
            "mxGeometry",
            x="20",
            y="80",
            width=str(width),
            height=str(height),
            attrib={"as": "geometry"},
        )
    for ident, name, table, x, y, w, h in BOXES:
        color = "#f2bb87" if entity else "#7bc8df"
        value = f"{table if entity else name}\n{name if entity else table}\n\n" + "\n".join(
            fields(name, entity)
        )
        cell = ET.SubElement(
            root,
            "mxCell",
            id=ident,
            value=value,
            vertex="1",
            parent="1",
            style=f"rounded=0;whiteSpace=wrap;html=0;align=left;verticalAlign=top;spacing=12;fontSize=16;fillColor={color};strokeColor=#3f555d;",
        )
        ET.SubElement(
            cell,
            "mxGeometry",
            x=str(x + ox),
            y=str(y + oy),
            width=str(w),
            height=str(h),
            attrib={"as": "geometry"},
        )
    for index, (source, target, label, points, _) in enumerate(EDGES):
        cell = ET.SubElement(
            root,
            "mxCell",
            id=f"edge{index}",
            value=label,
            edge="1",
            parent="1",
            source=source,
            target=target,
            style="endArrow=none;startArrow=none;html=0;fontSize=15;labelBackgroundColor=#ffffff;strokeColor=#41616b;",
        )
        geometry = ET.SubElement(cell, "mxGeometry", relative="1", attrib={"as": "geometry"})
        array = ET.SubElement(geometry, "Array", attrib={"as": "points"})
        for x, y in points[1:-1]:
            ET.SubElement(array, "mxPoint", x=str(x + ox), y=str(y + oy))
    note = ET.SubElement(
        root,
        "mxCell",
        id="notes",
        value="\n".join(NOTES),
        vertex="1",
        parent="1",
        style="text;html=0;align=left;verticalAlign=top;whiteSpace=wrap;fontSize=17;",
    )
    ET.SubElement(
        note,
        "mxGeometry",
        x=str(40 + ox),
        y=str(1375 + oy),
        width="2120",
        height="180",
        attrib={"as": "geometry"},
    )


def export(entity):
    directory = BASE.parent / ("Database Diagram" if entity else "class")
    stem = "Entity diagram" if entity else "class"
    original = (directory / (stem + ".jpg"), 3647 if entity else 1257, 1104 if entity else 1263)
    ox, oy = (720, 1300) if entity else (1320, 80)
    width, height = (3700, 2880) if entity else (3560, 1670)
    title = "Entity Diagram — Avatar & Feedback" if entity else "Class Diagram — Avatar & Feedback"
    svg_start = lambda w, h: (
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="{h}" viewBox="0 0 {w} {h}" font-family="Arial, sans-serif" fill="#173e43"><rect width="100%" height="100%" fill="white"/>'
    )
    encoded = base64.b64encode(original[0].read_bytes()).decode()
    svg = (
        svg_start(width, height)
        + f'<text x="25" y="45" font-size="30" font-weight="bold">{html.escape(title)} · 22/10/2026</text><image x="20" y="80" width="{original[1]}" height="{original[2]}" href="data:image/jpeg;base64,{encoded}"/><g transform="translate({ox},{oy})">'
        + module_svg(entity)
        + "</g></svg>"
    )
    (directory / (stem + ".updated.svg")).write_text(svg, encoding="utf-8")
    (directory / (stem + ".avatar-feedback.svg")).write_text(
        svg_start(2220, 1555) + module_svg(entity) + "</svg>", encoding="utf-8"
    )
    mxfile = ET.Element("mxfile", host="app.diagrams.net", version="24.7.17")
    drawio_page(mxfile, "Updated overall", entity, original)
    drawio_page(mxfile, "Avatar and feedback detail", entity)
    ET.ElementTree(mxfile).write(
        directory / (stem + ".updated.drawio"), encoding="utf-8", xml_declaration=True
    )
    print(f"Exported {stem}: updated SVG, detail SVG and editable draw.io (original unchanged).")


if __name__ == "__main__":
    export(False)
    export(True)
