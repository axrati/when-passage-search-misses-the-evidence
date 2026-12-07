# When Passage Search Misses the Evidence

This repository contains the numerical results and validation data for the passage-retrieval study. The archive includes anonymized per-query observations from the historical study, the expanded contract comparisons, the QASPER validation set and the relevance audit.

## Reproduce the results

Use Python 3.12. Clone the repository, verify the included archive and extract it into a fresh directory.

```sh
git clone https://github.com/axrati/when-passage-search-misses-the-evidence.git
cd when-passage-search-misses-the-evidence
shasum -a 256 -c data.zip.sha256 && mkdir release && unzip -q data.zip -d release
python3.12 -m venv .venv
. .venv/bin/activate
python -m pip install -r release/requirements.txt
python release/reproduce.py --out reproduced
python verify_expanded.py reproduced
```

The replay checks the archived files, reconstructs 53 compressed CSVs and validates the historical results, QASPER tables and author grades. The last command rebuilds `expanded/coverage.csv` and `expanded/summary.csv` from the 26 contract comparisons. For a second run, use a fresh output directory in both commands.

The per-query data are in `reproduced/inputs/`. For a first look at the results, open `reproduced/historical/grid-rank-metrics.csv` or `reproduced/qasper/summary.csv`. The historical column definitions are in `release/historical/DATA-DICTIONARY.txt`, and the origins of the observations and grades are in `release/PROVENANCE.txt`.

To rebuild the original searchable corpus from the publisher releases, see [Source datasets](SOURCES.md).

## Download the archive only

The 30 MiB ZIP includes the numerical datasets, replay scripts and a README. [Download data.zip](https://raw.githubusercontent.com/axrati/when-passage-search-misses-the-evidence/HEAD/data.zip) · [SHA-256 checksum](data.zip.sha256)

```sh
curl -fL --retry 3 -o data.zip https://raw.githubusercontent.com/axrati/when-passage-search-misses-the-evidence/HEAD/data.zip
```
