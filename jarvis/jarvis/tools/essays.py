"""Save essays and other writing as Word documents."""
import re
from pathlib import Path

from docx import Document


def _safe_name(title: str) -> str:
    name = re.sub(r'[<>:"/\\|?*\x00-\x1f]', " ", title).strip(" .")
    return re.sub(r"\s+", " ", name)[:80] or "Untitled"


def save_essay(title: str, text: str, folder: Path) -> Path:
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    doc = Document()
    doc.add_heading(title, level=0)
    for block in re.split(r"\n\s*\n|\n(?=#)", text.strip()):
        for line in block.splitlines():
            line = line.strip()
            if not line:
                continue
            heading = re.match(r"^(#{1,3})\s+(.*)", line)
            if heading:
                doc.add_heading(heading.group(2), level=len(heading.group(1)))
            else:
                doc.add_paragraph(line.replace("**", ""))
    base = _safe_name(title)
    path = folder / f"{base}.docx"
    n = 2
    while path.exists():
        path = folder / f"{base} ({n}).docx"
        n += 1
    doc.save(path)
    return path
