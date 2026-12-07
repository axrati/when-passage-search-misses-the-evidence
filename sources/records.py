"""Extract the source-native document ID and text for each record."""
from html.parser import HTMLParser
import json


class VisibleHTML(HTMLParser):
    def __init__(self):
        super().__init__()
        self.hidden = 0
        self.fragments = []

    def handle_starttag(self, tag, attrs):
        if tag in {"script", "style", "head"}:
            self.hidden += 1

    def handle_endtag(self, tag):
        if tag in {"script", "style", "head"}:
            self.hidden -= 1

    def handle_data(self, data):
        if not self.hidden:
            self.fragments.append(data)


def public_rows(source, folder):
    if source in {"acord", "scifact", "fiqa", "nfcorpus"}:
        corpus, = (folder / "extracted").rglob("corpus.jsonl")
        with corpus.open(encoding="utf-8") as stream:
            for line in stream:
                row = json.loads(line)
                yield str(row["_id"]), "\n".join(filter(None, (row.get("title", ""), row["text"])))
    elif source == "cuad":
        texts, = (folder / "extracted").rglob("full_contract_txt")
        for path in sorted(texts.rglob("*.txt")):
            yield path.relative_to(texts).as_posix(), path.read_bytes().decode("utf-8-sig")
    elif source == "edgar_ex10":
        path, = (folder / "downloads").glob("*.htm")
        html = VisibleHTML()
        html.feed(path.read_bytes().decode("utf-8"))
        html.close()
        yield path.name, " ".join(html.fragments)
    elif source in {"cms_ma_denial", "openfda_drug_enforcement"}:
        from .operations import operations_rows
        yield from operations_rows(source, folder)
    elif source in {"gitbugs", "nist_sp800_53"}:
        from .technology import technology_rows
        yield from technology_rows(source, folder)
    elif source == "sroie":
        from .receipts import receipt_rows
        yield from receipt_rows(folder)
    else:
        raise ValueError(f"Missing document extraction rule for {source}")
