"""Read FDA recalls and CMS forms from an already verified public-source folder."""
import json
from pathlib import Path

from pypdf import PdfReader
from .common import digest


def _field_values(obj):
    """Keep source field values in stable order, without repeating JSON keys in the text."""
    if isinstance(obj, dict):
        for key in sorted(obj):
            yield from _field_values(obj[key])
    elif isinstance(obj, list):
        for item in obj:
            yield from _field_values(item)
    elif obj is not None and str(obj).strip():
        yield str(obj).strip()


def _recalls(folder):
    paths = sorted(folder.glob("extracted/drug-enforcement-*/drug-enforcement-*.json"))
    if not paths:
        raise ValueError("The verified FDA snapshot needs an extracted recall partition")
    seen = set()
    for path in paths:
        data = json.loads(path.read_bytes())
        records = data["results"]
        if not records or data["meta"]["results"]["limit"] != len(records):
            raise ValueError("FDA partition count differs from its published metadata")
        for row in records:
            number = row["recall_number"].strip()
            # One published row in the 2026-11-30 snapshot has an empty recall_number.
            key = number or f"event-{row['event_id']}/row-{digest(row)}"
            if key in seen:
                raise ValueError("Duplicate FDA row identifier")
            seen.add(key)
            yield key, "\n".join(_field_values(row))


def _forms(folder):
    # Both form ZIPs supply parallel .docx/.pdf renditions. Extract each language once.
    templates = (
        ("CMS-10003:instructions:en", "downloads/*instructions*.pdf"),
        ("CMS-10003:notice:en", "extracted/integrated-denial-notice-*/*.pdf"),
        ("CMS-10003:notice:es", "extracted/spanish-integrated-denial-notice-*/*.pdf"),
    )
    for key, pattern in templates:
        paths = list(folder.glob(pattern))
        if len(paths) != 1:
            raise ValueError(f"Expected one canonical PDF for {key}, found {len(paths)}")
        text = "\n".join(page.extract_text() or "" for page in PdfReader(paths[0]).pages)
        if not text.strip():
            raise ValueError(f"Empty extracted CMS form: {key}")
        yield key, text


def operations_rows(source, folder):
    """Yield (native ID, local text) for duplicate screening in the specified release."""
    if source == "openfda_drug_enforcement":
        yield from _recalls(Path(folder))
    elif source == "cms_ma_denial":
        yield from _forms(Path(folder))
    else:
        raise ValueError(f"Unsupported operations dataset: {source}")
