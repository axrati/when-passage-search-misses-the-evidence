"""Shared file and fingerprint routines for the source releases."""
from contextlib import contextmanager
import hashlib
import json
from pathlib import Path
import re
import tempfile
import unicodedata


SOURCE_LOCK = Path(__file__).with_name("public-source-lock-v2.json")


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False,
                      allow_nan=False)


def digest(value):
    return hashlib.sha256(canonical(value).encode("utf-8")).hexdigest()


def normalized(text):
    return " ".join(re.findall(r"[^\W_]+", unicodedata.normalize("NFKC", text).casefold()))


def release_record(spec, receipt):
    inventory = receipt["inventory"]
    return {
        "version": spec["version"],
        "catalog_sha256": receipt["catalog_sha256"],
        "source_page": spec["source_url"],
        "terms_page": spec["terms_url"],
        "source_files": [
            {"filename": f["path"], "url": f["url"], **inventory["downloads/" + f["path"]]}
            for f in spec["files"]
        ],
        "inventory_sha256": digest(inventory),
        "inventory_file_count": len(inventory),
    }


@contextmanager
def atomic_directory(destination):
    destination = Path(destination).absolute()
    if destination.exists() or destination.is_symlink():
        raise FileExistsError(f"Choose a fresh output directory: {destination}")
    destination.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=f".{destination.name}-", dir=destination.parent) as temporary:
        staging = Path(temporary) / "complete"
        staging.mkdir()
        yield staging
        if destination.exists() or destination.is_symlink():
            raise FileExistsError(f"Another writer already published {destination}")
        staging.rename(destination)
