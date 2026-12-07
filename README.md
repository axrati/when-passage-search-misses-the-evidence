# When Passage Search Misses the Evidence

Reproduce the passage-retrieval results from anonymized, per-query observations. The release includes the historical study, the expanded contract comparisons, the QASPER validation set and the relevance audit. The replay runs locally with Python 3.12.

## Download the data

From the repository root, download the archive (30 MiB), verify its checksum and extract it into a fresh directory.

```sh
curl --fail --location --retry 3 --output data.zip \
  https://axm-search-research.s3.amazonaws.com/when-passage-search-misses-the-evidence/data.zip &&
  shasum -a 256 -c data.zip.sha256 &&
  mkdir release && unzip -q data.zip -d release
```

## Reproduce the results

```sh
python3.12 -m venv .venv
. .venv/bin/activate
python -m pip install -r release/requirements.txt
python release/reproduce.py --out reproduced
python verify_expanded.py reproduced
```

The replay checks the archived files, reconstructs 53 compressed CSVs and validates the historical results, QASPER tables and author grades. The last command rebuilds `expanded/coverage.csv` and `expanded/summary.csv` from the 26 contract comparisons. For a second run, use a fresh output directory in both commands.

The per-query data are in `reproduced/inputs/`. For a first look at the results, open `reproduced/historical/grid-rank-metrics.csv` or `reproduced/qasper/summary.csv`. The historical column definitions are in `release/historical/DATA-DICTIONARY.txt`, and the origins of the observations and grades are in `release/PROVENANCE.txt`.

To rebuild the original searchable corpus from the publisher releases, see [Source datasets](SOURCES.md).
