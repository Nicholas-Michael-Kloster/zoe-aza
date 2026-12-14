"""
Unified Poetry & Zine Studio — merges /usr/local/lib/nextos/poem.py with
/home/droid/poems/*.md CRUD, syllable/cadence analysis, and zero-JS chapbook HTML compiler.
"""

from __future__ import annotations

import datetime
import html
import re
from pathlib import Path
from typing import Any, Optional
from urllib.parse import unquote

from . import BadRequestError, get_poems_dir

POEM_FILENAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*\.md$")
DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def slugify(text: str) -> str:
    s = re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")
    return s or "untitled"


def est_syllables(word: str) -> int:
    w = re.sub(r"[^a-z]", "", word.lower())
    if not w:
        return 0
    if len(w) <= 3:
        return 1
    w = re.sub(r"(?:[^laeiouy]es|ed|[^laeiouy]e)$", "", w)
    w = re.sub(r"^y", "", w)
    groups = re.findall(r"[aeiouy]{1,2}", w)
    return max(1, len(groups))


def parse_poem(path: Path) -> tuple[str, str, list[str]]:
    raw = path.read_text(encoding="utf-8", errors="replace").splitlines()
    title = path.stem
    date_str = path.stem[:10] if re.match(r"^\d{4}-\d{2}-\d{2}", path.stem) else ""
    body: list[str] = []
    for i, line in enumerate(raw):
        if i == 0 and line.startswith("# "):
            title = line[2:].strip()
        elif i <= 2 and line.startswith("Date:"):
            date_str = line.split(":", 1)[1].strip()
        else:
            body.append(line)
    while body and not body[0].strip():
        body.pop(0)
    return title, date_str, body


def calc_streak(paths: list[Path]) -> int:
    dates: set[datetime.date] = set()
    for p in paths:
        m = re.match(r"^(\d{4}-\d{2}-\d{2})", p.name)
        if m:
            try:
                dates.add(datetime.date.fromisoformat(m.group(1)))
            except ValueError:
                pass
    if not dates:
        return 0
    cur = max(dates)
    today = datetime.date.today()
    if (today - cur).days > 1:
        return 0
    streak = 0
    while cur in dates:
        streak += 1
        cur -= datetime.timedelta(days=1)
    return streak


def analyze_cadence(body_lines: list[str]) -> dict[str, Any]:
    non_empty = [l for l in body_lines if l.strip()]
    words = [w for l in non_empty for w in re.findall(r"[A-Za-z']+", l)]
    uniq = len({w.lower() for w in words})
    richness = round((uniq / len(words) * 100.0), 1) if words else 0.0

    lines_analysis: list[dict[str, Any]] = []
    total_syllables = 0
    for idx, line in enumerate(body_lines, 1):
        syl = sum(est_syllables(w) for w in line.split()) if line.strip() else 0
        total_syllables += syl
        lines_analysis.append({
            "line_no": idx,
            "text": line,
            "syllables": syl,
        })

    avg_syl = round(total_syllables / len(non_empty), 1) if non_empty else 0.0
    return {
        "lines": lines_analysis,
        "total_lines": len(body_lines),
        "non_empty_lines": len(non_empty),
        "total_words": len(words),
        "unique_words": uniq,
        "unique_vocab_pct": richness,
        "total_syllables": total_syllables,
        "avg_syllables_per_line": avg_syl,
    }


def validate_poem_filename(raw_name: str, poems_dir: Optional[Path] = None) -> tuple[str, Path]:
    if not isinstance(raw_name, str) or "\x00" in raw_name:
        raise BadRequestError("Invalid poem filename")
    decoded = unquote(raw_name)
    if (
        not decoded
        or "\x00" in decoded
        or "/" in decoded
        or "\\" in decoded
        or ".." in decoded
        or decoded.startswith(".")
        or not POEM_FILENAME_RE.fullmatch(decoded)
    ):
        raise BadRequestError(f"Invalid poem filename: {decoded!r}")

    base = (poems_dir or get_poems_dir()).resolve()
    target = (base / decoded).resolve()
    if target.parent != base:
        raise BadRequestError("Invalid poem path")
    return decoded, target


def _zine_path(poems_dir: Path) -> Path:
    return poems_dir / "zine" / "index.html"


def list_poems(poems_dir: Optional[Path] = None) -> dict[str, Any]:
    pdir = poems_dir or get_poems_dir()
    pdir.mkdir(parents=True, exist_ok=True)
    files = sorted(pdir.glob("*.md"), reverse=True)
    streak = calc_streak(files)
    total_words = 0
    items: list[dict[str, Any]] = []

    for p in files:
        title, dt, body = parse_poem(p)
        words = sum(len(l.split()) for l in body)
        syls = sum(est_syllables(w) for l in body for w in l.split())
        total_words += words
        preview_lines = [l for l in body if l.strip()][:2]
        items.append({
            "file": p.name,
            "title": title or p.stem,
            "date": dt,
            "lines": len(body),
            "words": words,
            "syllables": syls,
            "preview": " / ".join(preview_lines)[:120],
        })

    zine_file = _zine_path(pdir)
    zine_bytes = zine_file.stat().st_size if zine_file.is_file() else 0

    return {
        "poems": items,
        "streak": streak,
        "total_words": total_words,
        "zine_url": "/zine",
        "zine_bytes": zine_bytes,
    }


def get_poems_summary(poems_dir: Optional[Path] = None) -> list[dict[str, Any]]:
    data = list_poems(poems_dir)
    return data["poems"][:24]


def read_poem(raw_name: str, poems_dir: Optional[Path] = None) -> Optional[dict[str, Any]]:
    name, target = validate_poem_filename(raw_name, poems_dir)
    if not target.is_file():
        return None
    content = target.read_text(encoding="utf-8", errors="replace")
    title, dt, body = parse_poem(target)
    return {
        "file": name,
        "title": title,
        "date": dt,
        "content": content,
        "body": "\n".join(body),
        "analysis": analyze_cadence(body),
    }


def save_poem(
    title: str,
    body: str = "",
    file: Optional[str] = None,
    date: Optional[str] = None,
    publish: bool = False,
    poems_dir: Optional[Path] = None,
) -> tuple[bool, dict[str, Any], Optional[dict[str, Any]]]:
    if not isinstance(title, str) or "\x00" in title:
        raise BadRequestError("Invalid poem title")
    if not isinstance(body, str) or "\x00" in body:
        raise BadRequestError("Invalid poem body")

    clean_title = title.strip()
    if not clean_title:
        raise BadRequestError("Poem title is required")

    if date is not None and str(date).strip():
        date_str = str(date).strip()
        if "\x00" in date_str or not DATE_RE.fullmatch(date_str):
            raise BadRequestError("Date must be YYYY-MM-DD")
        try:
            datetime.date.fromisoformat(date_str)
        except ValueError:
            raise BadRequestError("Invalid calendar date")
    else:
        date_str = datetime.date.today().isoformat()

    pdir = poems_dir or get_poems_dir()
    pdir.mkdir(parents=True, exist_ok=True)

    if file is not None and str(file).strip():
        fname, target = validate_poem_filename(str(file).strip(), pdir)
    else:
        fname = f"{date_str}-{slugify(clean_title)}.md"
        fname, target = validate_poem_filename(fname, pdir)

    created = not target.exists()
    normalized_body = body.replace("\r\n", "\n").replace("\r", "\n").rstrip()
    md_text = f"# {clean_title}\nDate: {date_str}\n\n"
    if normalized_body:
        md_text += f"{normalized_body}\n"

    tmp = target.with_suffix(".md.tmp")
    tmp.write_text(md_text, encoding="utf-8")
    tmp.replace(target)

    detail = read_poem(fname, pdir)
    assert detail is not None
    published = publish_zine(pdir) if publish else None
    return created, detail, published


def delete_poem(
    raw_name: str, publish: bool = False, poems_dir: Optional[Path] = None
) -> tuple[bool, str, Optional[dict[str, Any]]]:
    pdir = poems_dir or get_poems_dir()
    name, target = validate_poem_filename(raw_name, pdir)
    if not target.is_file():
        return False, name, None
    target.unlink()
    published = publish_zine(pdir) if publish else None
    return True, name, published


def publish_zine(poems_dir: Optional[Path] = None) -> dict[str, Any]:
    pdir = poems_dir or get_poems_dir()
    pdir.mkdir(parents=True, exist_ok=True)
    zine_dir = pdir / "zine"
    zine_dir.mkdir(parents=True, exist_ok=True)

    poems = sorted(pdir.glob("*.md"), reverse=True)
    cards: list[str] = []
    for p in poems:
        title, dt, body = parse_poem(p)
        escaped = "\n".join(html.escape(l) for l in body)
        cards.append(
            f"<article><h2>{html.escape(title)}</h2>"
            f"<time>{html.escape(dt)}</time>"
            f"<pre>{escaped}</pre></article>"
        )
    content = "\n".join(cards) if cards else "<p>No poems published yet.</p>"
    page = f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>NextOS Daily Chapbook · Creative Intelligence (Zoe)</title>
<style>
:root{{color-scheme:light dark}}
body{{max-width:42rem;margin:3rem auto;padding:0 1.25rem;font:18px/1.7 Georgia,serif;background:#111;color:#eae6df}}
header{{border-bottom:1px solid #333;padding-bottom:1rem;margin-bottom:2.5rem}}
h1{{font-size:1.8rem;letter-spacing:.04em;margin:0}}
.meta{{color:#888;font:13px monospace;margin-top:.4rem}}
article{{margin:0 0 3rem}}
h2{{font-size:1.3rem;margin:0 0 .2rem;color:#7ee7e7}}
time{{display:block;font:12px monospace;color:#888;margin-bottom:.8rem}}
pre{{font:17px/1.75 Georgia,serif;white-space:pre-wrap;margin:0}}
@media (prefers-color-scheme:light){{body{{background:#faf8f4;color:#1d1b18}}h2{{color:#0f5c5c}}header{{border-color:#ddd}}}}
</style></head><body>
<header><h1>Daily Chapbook</h1><div class="meta">Compiled by NextOS Poetry Studio &middot; {len(poems)} poem(s) &middot; Zero JS</div></header>
{content}
</body></html>"""

    out = zine_dir / "index.html"
    tmp = zine_dir / "index.html.tmp"
    tmp.write_text(page, encoding="utf-8")
    tmp.replace(out)

    return {
        "published": True,
        "count": len(poems),
        "bytes": out.stat().st_size,
        "zine_url": "/zine",
    }


def get_zine_html(poems_dir: Optional[Path] = None) -> bytes:
    pdir = poems_dir or get_poems_dir()
    out = _zine_path(pdir)
    if not out.is_file():
        publish_zine(pdir)
    return out.read_bytes()


__all__ = [
    "POEM_FILENAME_RE",
    "analyze_cadence",
    "calc_streak",
    "delete_poem",
    "est_syllables",
    "get_poems_summary",
    "get_zine_html",
    "list_poems",
    "parse_poem",
    "publish_zine",
    "read_poem",
    "save_poem",
    "slugify",
    "validate_poem_filename",
]
