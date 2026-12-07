"""Read published SROIE OCR transcriptions in source line order."""
from pathlib import Path
import re


def receipt_rows(folder):
    """Yield native split/receipt IDs and visible text from a verified SROIE release.

    The pinned mirror contains one OCR file with two invalid UTF-8 bytes. Decode
    each with the standard replacement character for screening, preserving the
    byte-exact original separately. Entity labels and model files stay unopened.
    """
    root = Path(folder) / "extracted/SROIE_v4/SROIE2019"
    for split in ("train", "test"):
        pages = {p.stem for p in (root / split / "img").glob("*.jpg")}
        boxes = sorted((root / split / "box").glob("*.txt"))
        if not pages or pages != {p.stem for p in boxes}:
            raise ValueError(f"SROIE {split} image IDs and OCR IDs are missing or different")
        for box in boxes:
            lines = []
            for number, line in enumerate(box.read_bytes().decode("utf-8-sig", errors="replace").splitlines(), 1):
                if not line.strip():
                    continue
                fields = line.split(",", 8)
                if len(fields) != 9 or not all(re.fullmatch(r"-?[0-9]+", x.strip()) for x in fields[:8]):
                    raise ValueError(f"Invalid SROIE OCR coordinates in {split}/{box.name}, line {number}")
                lines.append(fields[8])
            yield f"{split}/{box.stem}", "\n".join(lines)
