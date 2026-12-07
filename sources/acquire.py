"""Stage the registered public corpora locally and verify their contents offline."""
import argparse
from datetime import datetime, timezone
import fcntl
import hashlib
from http.client import IncompleteRead
import json
import os
from pathlib import Path, PurePosixPath
import re
import stat
import sys
import time
from urllib.error import ContentTooShortError, HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import Request, urlopen
from zipfile import BadZipFile, ZipFile

from .common import atomic_directory, SOURCE_LOCK, release_record


ROOT = Path(__file__).resolve().parents[1]
CATALOG = Path(__file__).with_name("catalog")
DEFAULT_DATA = ROOT / "data/public"
BLOCK = 1024 * 1024
MAX_UNPACKED = 8 * 1024 ** 3
RECEIPT_SCHEMA = "public-source-receipt-v1"
SEC_EXHIBIT = "https://www.sec.gov/Archives/edgar/data/1094808/000095012307011075/y38003exv10w1.htm"
SEC_SUBMISSION = SEC_EXHIBIT.rsplit("/", 1)[0] + "/0000950123-07-011075.txt"
# The SEC viewer injected this tag before </BODY> in the locked first capture.
SEC_CAPTURE_TAG = b'<script type="text/javascript"  src="/y-SOgK/nmZCA/QYVAB/jSxV/ia9fpmhmrtrftNO7wa/exMUAS0/XjVYJ/WQwe3M"></script>'


def relative_path(value):
    if not isinstance(value, str) or not value or "\\" in value or any(ord(c) < 32 for c in value):
        raise ValueError("Invalid relative data path")
    path = PurePosixPath(value)
    if not path.parts or path.is_absolute() or ".." in path.parts or re.match(r"^[A-Za-z]:", value):
        raise ValueError(f"Unsafe relative data path: {value}")
    return Path(*path.parts)


def check_dataset(dataset):
    for field in ("id", "version"):
        if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9._-]*", dataset[field]):
            raise ValueError(f"Invalid catalog {field}")
    seen = set()
    for f in dataset["files"]:
        path = relative_path(f["path"])
        if path in seen or type(f["extract"]) is not bool:
            raise ValueError("Duplicate catalog path or invalid extraction policy")
        seen.add(path)
        urls = [f["url"], *f.get("mirrors", [])]
        if any(urlsplit(url).scheme != "https" or not urlsplit(url).hostname or urlsplit(url).username for url in urls):
            raise ValueError("Catalog sources must be HTTPS URLs")
        if f.get("first_capture"):
            if dataset["id"] != "edgar_ex10" or urls != [SEC_EXHIBIT] or f["extract"]:
                raise ValueError("Only the identified SEC exhibit supports first-capture provenance")
        elif (not re.fullmatch(r"[0-9a-f]{64}", f.get("sha256", "")) or
              type(f.get("bytes")) is not int or f["bytes"] <= 0):
            raise ValueError(f"Missing release checksum or size: {path}")
    if not seen:
        raise ValueError("Dataset has no source files")


def catalog():
    datasets = {}
    for path in sorted(CATALOG.glob("*.json")):
        for dataset in json.loads(path.read_bytes()):
            check_dataset(dataset)
            if dataset["id"] in datasets:
                raise ValueError(f"Duplicate dataset ID: {dataset['id']}")
            datasets[dataset["id"]] = dataset
    return datasets


def checksum(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def signature(dataset):
    return hashlib.sha256(json.dumps(dataset, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def transfer_stream(src, dest, limit):
    size = 0
    digest = hashlib.sha256()
    with dest.open("wb") as output:
        while block := src.read(BLOCK):
            size += len(block)
            if size > limit:
                raise ValueError(f"{dest.name} exceeded its registered size limit")
            output.write(block)
            digest.update(block)
    return {"bytes": size, "sha256": digest.hexdigest()}


def remote_file(url, dest, limit, sec_user_agent, expected_size):
    req = Request(url)
    if urlsplit(url).hostname == "www.sec.gov":
        if not sec_user_agent or not re.fullmatch(r"[ -~]+", sec_user_agent) or not re.search(
                r"\S+\s+.*[^\s@]+@[^\s@]+\.[^\s@]+", sec_user_agent):
            raise ValueError("Set SEC_USER_AGENT to your project/name and contact email in your environment")
        req.add_unredirected_header("User-Agent", sec_user_agent)
    else:
        req.add_header("User-Agent", "semantic-search-research/1.0")
    for attempt in range(3):
        try:
            with urlopen(req, timeout=90) as response:
                observed = transfer_stream(response, dest, limit)
                length = response.headers.get("Content-Length", "")
                if ((length.isdigit() and observed["bytes"] != int(length)) or
                        (expected_size is not None and observed["bytes"] < expected_size)):
                    raise ContentTooShortError(f"Incomplete download of {dest.name}", None)
                return observed
        except HTTPError as exc:
            if exc.code not in (408, 429, 500, 502, 503, 504) or attempt == 2:
                raise
            retry_after = exc.headers.get("Retry-After", "")
            if retry_after and (not retry_after.isdigit() or int(retry_after) > 60):
                raise
            time.sleep(max(2 ** attempt, int(retry_after or 0)))
        except (TimeoutError, URLError, ConnectionError, IncompleteRead) as exc:
            if attempt == 2:
                raise OSError(f"Download interrupted for {dest.name}") from exc
            time.sleep(2 ** attempt)


def check_exhibit(path):
    body = path.read_bytes().lower()
    if not all(marker in body for marker in (b"<html", b"miva", b"perot", b"master services agreement")):
        raise ValueError("Received content does not identify the registered SEC exhibit")


def locked_exhibit(spec, dest, sec_user_agent, locked_record):
    """Recover the original HTML rendition when the SEC changes its viewer markup."""
    entry, = locked_record["source_files"]
    if (entry["filename"], entry["url"]) != (spec["path"], SEC_EXHIBIT):
        raise ValueError("Unexpected accession or filename in the SEC exhibit lock")
    expected = {key: entry[key] for key in ("bytes", "sha256")}
    try:
        observed = remote_file(SEC_EXHIBIT, dest, 20 * BLOCK, sec_user_agent, None)
    except (OSError, ValueError):
        observed = None
    if observed == expected:
        return observed, SEC_EXHIBIT

    remote_file(SEC_SUBMISSION, dest, 20 * BLOCK, sec_user_agent, None)
    documents = re.findall(rb"^<DOCUMENT>\n.*?^</DOCUMENT>\n", dest.read_bytes(), re.M | re.S)
    filename = b"<FILENAME>" + spec["path"].encode("ascii")
    matches = [doc for doc in documents if filename in doc.partition(b"\n<TEXT>\n")[0].splitlines()]
    body_end = b"\n</BODY>\n"
    if len(matches) != 1 or matches[0].count(body_end) != 1:
        raise ValueError("Could not identify the registered exhibit in the SEC submission")
    captured = matches[0].replace(body_end, b"\n" + SEC_CAPTURE_TAG + b"</BODY>\n")
    observed = {"bytes": len(captured), "sha256": hashlib.sha256(captured).hexdigest()}
    if observed != expected:
        raise ValueError("SEC submission exhibit differs from the pinned release")
    dest.write_bytes(captured)
    return observed, SEC_SUBMISSION


def get_file(spec, dest, from_dir, sec_user_agent, locked_record=None):
    limit = spec.get("bytes", 20 * BLOCK)
    if from_dir is not None:
        with (Path(from_dir) / relative_path(spec["path"])).open("rb") as source:
            observed = transfer_stream(source, dest, limit)
        origin = "local_import"
    elif spec.get("first_capture") and locked_record is not None:
        observed, origin = locked_exhibit(spec, dest, sec_user_agent, locked_record)
    else:
        for url in [spec["url"], *spec.get("mirrors", [])]:
            try:
                observed = remote_file(url, dest, limit, sec_user_agent, spec.get("bytes"))
                origin = url
                if not spec.get("first_capture") and observed["sha256"] != spec["sha256"]:
                    raise ValueError(f"Release SHA-256 mismatch for {dest.name}")
                break
            except (OSError, ValueError) as error:
                last_error = error
        else:
            raise last_error
    if spec.get("first_capture"):
        check_exhibit(dest)
    elif observed != {"bytes": spec["bytes"], "sha256": spec["sha256"]}:
        raise ValueError(f"Release checksum or byte count mismatch for {dest.name}")
    return observed, origin


def unpack(path, target, stage, inventory):
    with ZipFile(path) as archive:
        members = archive.infolist()
        if len(members) > 100_000 or sum(m.file_size for m in members) > MAX_UNPACKED:
            raise ValueError(f"Archive exceeds extraction limits: {path.name}")
        target.mkdir(parents=True)
        for member in members:
            relative = relative_path(member.filename)
            if stat.S_IFMT(member.external_attr >> 16) not in (0, stat.S_IFREG, stat.S_IFDIR):
                raise ValueError(f"Unsupported archive entry type: {member.filename}")
            output = target / relative
            if member.is_dir():
                output.mkdir(parents=True, exist_ok=True)
                continue
            output.parent.mkdir(parents=True, exist_ok=True)
            if output.exists():
                raise ValueError(f"Duplicate archive member: {member.filename}")
            with archive.open(member) as source:
                info = transfer_stream(source, output, member.file_size)
            if info["bytes"] != member.file_size:
                raise ValueError(f"Incomplete archive member: {member.filename}")
            inventory[output.relative_to(stage).as_posix()] = info


def install_path(dataset, root):
    folder = Path(root) / dataset["id"] / dataset["version"]
    if folder.parent.is_symlink() or folder.is_symlink():
        raise ValueError(f"Unexpected symlink in the installation path: {folder}")
    return folder


def read_receipt(folder, dataset):
    path = folder / "manifest.json"
    if path.is_symlink() or not path.is_file():
        raise ValueError(f"Expected a regular receipt file: {path}")
    try:
        manifest = json.loads(path.read_bytes())
    except ValueError as exc:
        raise ValueError(f"Invalid receipt JSON: {path}") from exc
    expected = {"schema": RECEIPT_SCHEMA, "dataset": dataset["id"], "version": dataset["version"],
                "catalog_sha256": signature(dataset), "source_page": dataset["source_url"],
                "terms_url": dataset["terms_url"]}
    if not isinstance(manifest, dict) or any(manifest.get(k) != v for k, v in expected.items()):
        raise ValueError(f"Receipt does not match the registered release: {path}")
    try:
        acquired = datetime.fromisoformat(manifest.get("acquired_utc"))
        if acquired.utcoffset() != timezone.utc.utcoffset(None):
            raise ValueError
    except (ValueError, TypeError):
        raise ValueError(f"Invalid acquisition timestamp in {path}") from None
    sources = manifest.get("sources")
    if not isinstance(sources, dict) or set(sources) != {spec["path"] for spec in dataset["files"]}:
        raise ValueError(f"Invalid receipt sources: {path}")
    for spec in dataset["files"]:
        source = sources[spec["path"]]
        origins = ["local_import", spec["url"], *spec.get("mirrors", [])]
        identity = "pinned_sha256"
        if spec.get("first_capture"):
            origins.append(SEC_SUBMISSION)
            identity = "first_capture"
            if isinstance(source, dict) and source.get("obtained_from") == SEC_SUBMISSION:
                identity = "reconstructed_first_capture"
        if (not isinstance(source, dict) or source.get("identity") != identity or
                source.get("source_url") != spec["url"] or source.get("obtained_from") not in origins):
            raise ValueError(f"Invalid acquisition source for {spec['path']} in {path}")
    inventory = manifest.get("inventory")
    if not isinstance(inventory, dict):
        raise ValueError(f"Invalid inventory in {path}")
    for name, record in inventory.items():
        if (not isinstance(record, dict) or type(record.get("bytes")) is not int or record["bytes"] < 0 or
                not isinstance(record.get("sha256"), str) or not re.fullmatch(r"[0-9a-f]{64}", record["sha256"])):
            raise ValueError(f"Invalid checksum record for {name} in {path}")
    return manifest


def verify_dataset(dataset, root):
    check_dataset(dataset)
    folder = install_path(dataset, root)
    manifest = read_receipt(folder, dataset)
    inventory = manifest["inventory"]
    actual = set()
    for path in folder.rglob("*"):
        mode = path.lstat().st_mode
        if not (stat.S_ISDIR(mode) or stat.S_ISREG(mode)):
            raise ValueError(f"Expected a regular file or directory: {path}")
        if stat.S_ISREG(mode) and path != folder / "manifest.json":
            actual.add(path.relative_to(folder).as_posix())
    if set(inventory) != actual:
        raise ValueError(f"Installed file list differs from the receipt in {folder}")
    for name, record in inventory.items():
        path = folder / relative_path(name)
        if path.stat().st_size != record["bytes"] or checksum(path) != record["sha256"]:
            raise ValueError(f"Checksum mismatch: {path}")
    expected_paths = set()
    for spec in dataset["files"]:
        relative = relative_path(spec["path"])
        name = (Path("downloads") / relative).as_posix()
        expected_paths.add(name)
        if name not in actual:
            raise ValueError(f"Missing registered source: {name}")
        if spec.get("first_capture"):
            if inventory[name]["bytes"] > 20 * BLOCK:
                raise ValueError(f"First capture exceeds the size limit: {name}")
            check_exhibit(folder / name)
        elif inventory[name] != {"bytes": spec["bytes"], "sha256": spec["sha256"]}:
            raise ValueError(f"Release receipt mismatch: {name}")
        if spec["extract"]:
            parent = Path("extracted") / relative.with_suffix("")
            with ZipFile(folder / name) as archive:
                for member in archive.infolist():
                    if member.is_dir():
                        continue
                    member_name = (parent / relative_path(member.filename)).as_posix()
                    expected_paths.add(member_name)
                    record = inventory.get(member_name)
                    if record is None or record["bytes"] != member.file_size:
                        raise ValueError(f"Archive member size or presence mismatch: {member_name}")
                    with archive.open(member) as src:
                        if hashlib.file_digest(src, "sha256").hexdigest() != record["sha256"]:
                            raise ValueError(f"Archive member checksum mismatch: {member_name}")
    if actual != expected_paths:
        raise ValueError(f"Release contents differ from the archived member list in {folder}")
    return manifest


def fetch_dataset(dataset, root, *, from_dir=None, sec_user_agent=None, locked_record=None):
    check_dataset(dataset)
    folder = install_path(dataset, root)
    parent = folder.parent
    parent.mkdir(parents=True, exist_ok=True)
    if from_dir is not None:
        nested = Path(from_dir) / dataset["id"] / dataset["version"] / "downloads"
        if nested.is_dir():
            from_dir = nested
    def check_lock(receipt):
        if locked_record is not None:
            if release_record(dataset, receipt) != locked_record:
                raise ValueError(f"Input differs from the pinned release for {dataset['id']}. Restore the saved originals with --from-dir.")
        return receipt
    lock_path = parent / ".setup.lock"
    if lock_path.is_symlink():
        raise ValueError(f"Unexpected symlink: {lock_path}")
    with lock_path.open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        if folder.exists():
            return check_lock(verify_dataset(dataset, root))
        with atomic_directory(folder) as stage:
            inventory, sources = {}, {}
            for spec in dataset["files"]:
                relative = relative_path(spec["path"])
                dest = stage / "downloads" / relative
                dest.parent.mkdir(parents=True, exist_ok=True)
                info, origin = get_file(spec, dest, from_dir, sec_user_agent, locked_record)
                inventory[dest.relative_to(stage).as_posix()] = info
                sources[spec["path"]] = {"source_url": spec["url"], "obtained_from": origin,
                                         "identity": "first_capture" if spec.get("first_capture") else "pinned_sha256"}
                if origin == SEC_SUBMISSION:
                    sources[spec["path"]]["identity"] = "reconstructed_first_capture"
                if spec["extract"]:
                    unpack(dest, stage / "extracted" / relative.with_suffix(""), stage, inventory)
            receipt = {"schema":RECEIPT_SCHEMA, "dataset":dataset["id"], "version":dataset["version"],
                       "catalog_sha256":signature(dataset), "acquired_utc":datetime.now(timezone.utc).isoformat(),
                       "source_page":dataset["source_url"], "terms_url":dataset["terms_url"], "sources":sources,
                       "inventory":inventory}
            check_lock(receipt)
            (stage/"manifest.json").write_text(json.dumps(receipt, indent=2, sort_keys=True)+"\n", encoding="utf-8")
    return receipt


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("list", "setup", "fetch", "verify"))
    parser.add_argument("datasets", nargs="*", metavar="DATASET")
    parser.add_argument("--data-dir", type=Path, default=DEFAULT_DATA)
    parser.add_argument("--from-dir", type=Path, help="Import the named source files from this directory instead of downloading")
    args = parser.parse_args(argv)
    all_data = catalog()
    ids = args.datasets or sorted(all_data)
    if set(ids) - set(all_data):
        parser.error("Unknown dataset. Available: " + ", ".join(sorted(all_data)))
    if args.from_dir and args.action not in {"setup", "fetch"}:
        parser.error("Use --from-dir with setup or fetch")
    locked = None
    if args.action == "setup":
        lock = json.loads(SOURCE_LOCK.read_bytes())
        if not isinstance(lock, dict) or lock.get("schema") != "public-acquisition-lock-v1":
            parser.error("Invalid public acquisition lock")
        locked = lock.get("sources")
        if (not isinstance(locked, dict) or locked.keys() != all_data.keys()
                or any(not isinstance(release, dict) for release in locked.values())):
            parser.error("The acquisition lock must specify a release for every catalog source")
    failure = False
    for id_ in dict.fromkeys(ids):
        ds = all_data[id_]
        try:
            if args.action == "list":
                print(f"{id_}  {ds['version']}  {ds['title']}")
                continue
            if args.action in {"setup", "fetch"}:
                ua = None
                if id_ == "edgar_ex10" and not args.from_dir:
                    ua = os.environ.get("SEC_USER_AGENT")
                receipt = fetch_dataset(ds, args.data_dir, from_dir=args.from_dir, sec_user_agent=ua,
                                        locked_record=locked[id_] if locked is not None else None)
            else:
                receipt = verify_dataset(ds, args.data_dir)
            print(f"{id_}: {len(receipt['inventory'])} files, {args.data_dir/id_/ds['version']}")
        except (OSError, ValueError, KeyError, BadZipFile) as exc:
            print(f"{id_}: {exc}", file=sys.stderr)
            failure = True
    return int(failure)


if __name__ == "__main__":
    sys.exit(main())
