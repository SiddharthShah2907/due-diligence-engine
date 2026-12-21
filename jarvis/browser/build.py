"""Inline src/style.css and src/app.js into one file: dist/jarvis.html."""
from pathlib import Path

here = Path(__file__).parent
html = (here / "src" / "index.html").read_text(encoding="utf-8")
html = html.replace("/*STYLE*/", (here / "src" / "style.css").read_text(encoding="utf-8"))
html = html.replace("/*SCRIPT*/", (here / "src" / "app.js").read_text(encoding="utf-8"))
out = here / "dist" / "jarvis.html"
out.parent.mkdir(exist_ok=True)
out.write_text(html, encoding="utf-8")
print(f"Built {out} ({len(html) // 1024} KB)")
