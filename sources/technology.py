"""Read the pinned GitBugs reports and OSCAL controls for the public-source comparison."""
import csv
import hashlib
import json
from pathlib import Path
import re


# The publisher puts two of the report tables inside ZIPs. Select only the report
# member, excluding AppleDouble metadata and the private duplicate-link tables.
BUG_TABLES = {
    "cassandra": "downloads/cassandra/cassandra_bugs.csv",
    "firefox": "downloads/firefox/Firefox_bugs.csv",
    "hadoop": "downloads/hadoop/hadoop_bugs.csv",
    "hbase": "downloads/hbase/hbase_bugs.csv",
    "mozillacore": "extracted/mozillacore/Core_bugs.csv/Core_bugs.csv",
    "ms_vscode_bugs": "extracted/ms_vscode_bugs/vscode_bugs.csv/vscode_bugs.csv",
    "seamonkey": "downloads/seamonkey/SeaMonkey_bugs.csv",
    "spark": "downloads/spark/spark_bugs.csv",
    "thunderbird": "downloads/thunderbird/Thunderbird_bugs.csv",
}
EMAIL = re.compile(r"(?<![A-Za-z0-9_.%+-])[A-Za-z0-9_.%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
PARAM_REF = re.compile(r"\{\{\s*insert:\s*param,\s*([^\s}]+)\s*\}\}")


def _issue_rows(path, project):
    seen = {}
    csv.field_size_limit(max(csv.field_size_limit(), 64 * 1024 * 1024))
    with path.open(encoding="utf-8-sig", newline="") as source:
        reader = csv.DictReader(source)
        if not {"Issue id", "Summary", "Description"} <= set(reader.fieldnames or ()):
            raise ValueError(f"Missing GitBugs report fields in {project}")
        for row in reader:
            native_id = row["Issue id"].strip()
            if not native_id:
                raise ValueError(f"Missing GitBugs issue ID in {project}")
            text = "\n".join(row[key].strip() for key in ("Summary", "Description") if row[key].strip())
            if not text:
                raise ValueError(f"Missing issue text for {project}/{native_id}")
            fingerprint = hashlib.sha256(text.encode()).digest()
            if native_id in seen:
                # The pinned VS Code release repeats one ID with identical visible text.
                if seen[native_id] != fingerprint:
                    raise ValueError(f"Conflicting issue text for {project}/{native_id}")
                continue
            seen[native_id] = fingerprint
            yield f"{project}/{native_id}", EMAIL.sub("[email]", text)


def _descendants(nodes, child_key):
    for node in nodes:
        yield node
        yield from _descendants(node.get(child_key, []), child_key)


def _parameter_labels(controls):
    labels = {}
    for control in controls:
        for param in control.get("params", []):
            if "label" in param:
                label = param["label"]
            else:
                selection = param["select"]
                label = selection.get("how-many", "one") + " of: " + ", ".join(selection["choice"])
            key = param["id"]
            if key in labels:
                raise ValueError(f"Repeated OSCAL parameter ID: {key}")
            labels[key] = label
    return labels


def _visible_prose(text, labels, visited=()):
    def expand(match):
        key = match.group(1)
        if key not in labels or key in visited:
            raise ValueError(f"Broken OSCAL parameter reference: {key}")
        return "[" + _visible_prose(labels[key], labels, (*visited, key)) + "]"
    return PARAM_REF.sub(expand, text)


def _nist_rows(folder):
    path = folder / "downloads/NIST_SP-800-53_rev5_catalog.json"
    catalog = json.loads(path.read_bytes())["catalog"]
    controls = [c for g in _descendants(catalog["groups"], "groups")
                for c in _descendants(g.get("controls", []), "controls")]
    labels = _parameter_labels(controls)
    seen = set()
    for control in controls:
        key = control["id"]
        if not key or key in seen:
            raise ValueError(f"Missing or repeated OSCAL control ID: {key}")
        seen.add(key)
        properties = {p["name"]: p["value"] for p in control.get("props", []) if "class" not in p}
        heading = properties.get("label", key) + " " + control["title"]
        lines = [heading]
        if properties.get("status"):
            lines.append(properties["status"])
        for part in _descendants(control.get("parts", []), "parts"):
            for field in ("title", "prose"):
                if part.get(field):
                    lines.append(_visible_prose(part[field], labels))
        yield key, "\n".join(lines)


def technology_rows(source, folder):
    """Yield stable native IDs and visible plain text from one verified release directory."""
    source_id = source["id"] if isinstance(source, dict) else source
    folder = Path(folder)
    if source_id == "gitbugs":
        for project, table in BUG_TABLES.items():
            yield from _issue_rows(folder / table, project)
    elif source_id == "nist_sp800_53":
        yield from _nist_rows(folder)
    else:
        raise ValueError(f"Unknown technology source: {source_id}")
