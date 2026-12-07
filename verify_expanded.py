"""Rebuild and verify the expanded collection's coverage and reference-policy tables."""
import argparse
import csv
import json
import tempfile
from itertools import product
from pathlib import Path


TIERS = ("curated", "p10", "p50", "p100")
REFERENCE_SCOPES = {"mixed", "edgar_only", "supplied", "mixed_eligible_core", "edgar_only_eligible_core"}


def aggregate(reproduced, protocol, cells):
    measured = {}
    reference = {}
    geometry = protocol["policies"]
    for cell in cells:
        policy, arm = cell.split("/")
        with (reproduced / "expanded-cells" / cell / "rank-metrics.csv").open(newline="") as stream:
            for row in csv.DictReader(stream):
                if row["level"] != "all" or row["stratum"] != "all":
                    continue
                scope, tier, method = row["scope"], row["population"], row["method"]
                if scope == "mixed":
                    key = policy, method, tier
                    if measured.setdefault(key, row["scheduled"]) != row["scheduled"]:
                        raise ValueError(f"Conflicting wording counts for {key}")
                if policy == geometry["reference"] and scope in REFERENCE_SCOPES:
                    if scope == "supplied" and arm.startswith("hosted-eligible-"):
                        row["scope"] = "supplied_eligible_subset"
                    key = row["scope"], tier, method
                    if reference.setdefault(key, row) != row:
                        raise ValueError(f"Conflicting reference rows for {key}")

    policies = [f"token_{size}_{int(size * fraction)}"
                for size, fraction in product(geometry["word_limits"], geometry["overlap_fractions"])]
    policies.append(geometry["additional"])
    coverage = []
    for key in product(policies, protocol["methods"], TIERS):
        policy, method, tier = key
        coverage.append(dict(policy=policy, method=method, tier=tier,
                             status="measured" if key in measured else "unmeasured",
                             wordings=measured.get(key, "")))
    return {"coverage.csv": coverage, "summary.csv": [reference[key] for key in sorted(reference)]}


def verify(reproduced):
    inputs = reproduced / "inputs"
    published = inputs / "expanded"
    protocol = json.loads((inputs / "protocol/passage-revision-v1.json").read_bytes())
    manifest = json.loads((published / "manifest.json").read_bytes())
    tables = aggregate(reproduced, protocol, manifest["public_cell_manifests"])

    with tempfile.TemporaryDirectory(dir=reproduced) as temporary:
        stage = Path(temporary)
        for name, rows in tables.items():
            if not rows:
                raise ValueError(f"No rows reconstructed for {name}")
            with (stage / name).open("w", encoding="utf-8", newline="") as stream:
                writer = csv.DictWriter(stream, fieldnames=list(rows[0]))
                writer.writeheader()
                writer.writerows(rows)
            if (stage / name).read_bytes() != (published / name).read_bytes():
                raise ValueError(f"Reconstructed {name} differs from the release")
        output = reproduced / "expanded"
        output.mkdir(exist_ok=True)
        for name in tables:
            (stage / name).replace(output / name)
    print(f"Verified {len(tables['coverage.csv'])} coverage rows and "
          f"{len(tables['summary.csv'])} reference rows in {output}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("reproduced", type=Path, help="Output directory from reproduce.py")
    args = parser.parse_args()
    try:
        verify(args.reproduced)
    except (OSError, ValueError) as error:
        parser.exit(1, f"{error}\n")
