"""The user's CVs, one for each kind of role if they want, and a cover letter made into a file."""
import io
import os
import re
import zipfile
from pathlib import Path
from xml.sax.saxutils import escape

from .files import save
from .roles import ROLES

DEFAULT_PATH = "private/cvs"
ANY = "any"
LARGEST = 5 * 1024 * 1024


class FileError(Exception):
    """The file cannot be used. Safe to show."""


def cvs_path():
    return Path(os.environ.get("ROLEMATCH_CVS") or DEFAULT_PATH)


def cvs():
    """{role or any: path}, at most one for each."""
    found = {}
    for role in (ANY, *ROLES):
        files = sorted((cvs_path() / role).glob("*.pdf")) if (cvs_path() / role).is_dir() else []
        if files:
            found[role] = files[0]
    return found


def cv_for(role):
    kept = cvs()
    return kept.get(role) or kept.get(ANY)


def file_name(given):
    """What the employer will see, so it stays as the user named it, without anything a computer could stumble over."""
    name = re.sub(r"[^\w .()-]+", " ", re.split(r"[\\/]", given or "")[-1])
    name = re.sub(r"\s+", " ", re.sub(r"\.pdf$", "", name, flags=re.I)).strip(" .")
    return (name[:100] or "CV") + ".pdf"


def keep_cv(role, name, content):
    if role not in (ANY, *ROLES):
        raise FileError("Choose which roles this CV is for")
    if not content:
        raise FileError("Choose a file first")
    if len(content) > LARGEST:
        raise FileError("That file is larger than 5 MB")
    if not content.startswith(b"%PDF-"):
        raise FileError("That is not a PDF. In Word, choose Save as and then PDF")
    old = cvs().get(role)
    new = cvs_path() / role / file_name(name)
    save(new, content)
    if old and old != new:
        old.unlink(missing_ok=True)


def remove_cv(role):
    old = cvs().get(role)
    if old:
        old.unlink(missing_ok=True)


def letter_file(text):
    """The cover letter as a Word document: one paragraph for each block of text."""
    def paragraph(block):
        lines = "<w:br/>".join(f'<w:t xml:space="preserve">{escape(line)}</w:t>' for line in block.split("\n"))
        return f'<w:p><w:pPr><w:spacing w:after="200" w:line="276" w:lineRule="auto"/></w:pPr><w:r><w:rPr><w:sz w:val="22"/></w:rPr>{lines}</w:r></w:p>'
    clean = re.sub(r"[^\t\n\x20-\ud7ff\ue000-\ufffd\U00010000-\U0010ffff]", "", text)
    body = "".join(paragraph(block) for block in re.split(r"\n{2,}", clean.strip()))
    head = '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
    parts = {
        "[Content_Types].xml": f'{head}<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
        '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
        '<Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/></Types>',
        "_rels/.rels": f'{head}<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" '
        'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/></Relationships>',
        "word/document.xml": f'{head}<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:body>{body}'
        '<w:sectPr><w:pgSz w:w="11906" w:h="16838"/><w:pgMar w:top="1440" w:right="1440" w:bottom="1440" w:left="1440" w:header="708" '
        'w:footer="708" w:gutter="0"/></w:sectPr></w:body></w:document>',
    }
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as file:
        for name, content in parts.items():
            file.writestr(name, content)
    return out.getvalue()
