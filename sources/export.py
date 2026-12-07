"""Rebuild and verify the document collection used in the historical study."""
import argparse
import hashlib
import json
from pathlib import Path

from .acquire import DEFAULT_DATA, catalog, verify_dataset
from .common import SOURCE_LOCK, atomic_directory, canonical, normalized, release_record
from .records import public_rows


TEXT_LOCK = Path(__file__).with_name("public-text-lock.json")


def export(root, out):
    releases = catalog()
    originals = json.loads(SOURCE_LOCK.read_bytes())["sources"]
    expected = json.loads(TEXT_LOCK.read_bytes())["sources"]
    if releases.keys() != originals.keys() or releases.keys() != expected.keys():
        raise ValueError("Catalog and inventory locks cover different sources")
    with atomic_directory(out) as stage:
        for name, spec in sorted(releases.items()):
            if release_record(spec, verify_dataset(spec, root)) != originals[name]:
                raise ValueError(f"Publisher files differ from the registered release for {name}")

            fingerprint = hashlib.sha256()
            count = searchable = words = 0
            path = stage / f"{name}.jsonl"
            with path.open("w", encoding="utf-8", newline="\n") as stream:
                for native_id, original in public_rows(name, root / name / spec["version"]):
                    text = normalized(original)
                    length = text.count(" ") + 1 if text else 0
                    row = [native_id, hashlib.sha256(text.encode()).hexdigest(), length]
                    fingerprint.update((canonical(row) + "\n").encode())
                    stream.write(canonical({"id": native_id, "text": original}) + "\n")
                    count += 1
                    searchable += bool(length)
                    words += length

            actual = {
                "records": count,
                "searchable": searchable,
                "empty_after_normalization": count - searchable,
                "word_count": words,
                "rows_sha256": fingerprint.hexdigest(),
            }
            if actual != expected[name]:
                raise ValueError(f"Extracted records differ from the study inventory for {name}")
            print(f"{name}: {count:,} records verified", flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data-dir", type=Path, default=DEFAULT_DATA)
    parser.add_argument("--out", type=Path, default=DEFAULT_DATA.parent / "documents")
    args = parser.parse_args()
    export(args.data_dir, args.out)
