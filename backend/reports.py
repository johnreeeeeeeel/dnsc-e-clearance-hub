"""Registrar report export: CSV + JSON + XML, masked IDs (R10, R16).

Student IDs are masked ("2024-12345" becomes "2024-***45") and names are left out.
"""
import csv
import io
import json
import re
import xml.etree.ElementTree as ET

import clearance
import config
import db

FORMATS = {"csv": "text/csv", "json": "application/json", "xml": "application/xml"}
_ID_RE = re.compile(r"^\d{4}-\d{5}$")
COLUMNS = ["student", "program", "year_level", "overall"] + [o.lower() for o in db.OFFICES]


def mask_id(student_id):
    return student_id[:4] + "-***" + student_id[-2:] if _ID_RE.match(student_id or "") else "****"


def build_rows(conn):
    rows = []
    for sid in sorted(db.student_ids(conn)):
        d = clearance.student_clearance(conn, sid)
        row = {"student": mask_id(sid), "program": d["program"], "year_level": d["year_level"],
               "overall": d["overall"]}
        for o in d["offices"]:
            row[o["office"].lower()] = o["status"]
        rows.append(row)
    return rows


def build_report(conn, fmt):
    """Return (bytes, mimetype). fmt must be a key of FORMATS."""
    rows = build_rows(conn)
    if fmt == "json":
        text = json.dumps({"generated_at": config.now_iso(), "count": len(rows), "students": rows},
                          indent=2)
    elif fmt == "xml":
        root = ET.Element("clearance_report", generated_at=config.now_iso(), count=str(len(rows)))
        for r in rows:
            el = ET.SubElement(root, "student")
            for col in COLUMNS:
                ET.SubElement(el, col).text = str(r[col])
        ET.indent(root)
        text = ET.tostring(root, encoding="unicode", xml_declaration=False)
        text = '<?xml version="1.0" encoding="UTF-8"?>\n' + text
    else:
        buf = io.StringIO()
        writer = csv.DictWriter(buf, fieldnames=COLUMNS, lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)
        text = buf.getvalue()
    return text.encode("utf-8"), FORMATS[fmt]