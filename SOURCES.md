# Rebuild the source documents

The historical collection contains 283,656 records from eleven publisher releases. The commands below recreate one JSONL file per source, with the publisher's document ID and extracted text. Each source's catalog entry lists its upstream URLs and terms. [Source catalog](sources/catalog)

Use Python 3.12 on macOS or Linux. Allow about 4 GiB for the downloads, extracted files and JSONL output. Set `SEC_USER_AGENT` to your project name and working email for the SEC exhibit.

```sh
python3.12 -m venv .venv
. .venv/bin/activate
python -m pip install pypdf==7.2.0
export SEC_USER_AGENT='Your Project your-email@example.org'
python -m sources.acquire setup
python -m sources.export
```

`setup` verifies each original against the study's checksums. If the SEC has changed its HTML viewer, setup takes the exhibit from the official full filing, restores the viewer markup from the original capture, and verifies the result against the original file’s size and SHA-256. If a publisher has replaced a file, use a saved copy of that release. For a directory organized as `SOURCE/VERSION/downloads/`, run `python -m sources.acquire setup --from-dir /path/to/originals`.

`export` checks document IDs, normalized text, word counts and row order against the study inventory. It writes the verified collection to `data/documents/`. Of the 283,656 records, 283,617 have searchable text. To repeat the export, choose a fresh destination with `--out`. [Source checksums](sources/public-source-lock-v2.json) · [Text inventory](sources/public-text-lock.json)

The later EDGAR and QASPER evaluations have separate inputs. In the extracted numerical release, `edgar/selected.jsonl` lists the 500 additional filing URLs and their source hashes. QASPER used the development split in the publisher’s v0.3 train/dev archive (SHA-256 `a28fdf966db827bcee3d873107d6b6669864fb7ca8fbf73a192f5e39191bdb5a`). The numerical replay covers both evaluations. [QASPER v0.3 data](https://qasper-dataset.s3.us-west-2.amazonaws.com/qasper-train-dev-v0.3.tgz) · [Reproduce the results](README.md)
