"""Turn a website or an uploaded PDF/CSV/DOCX into clean text chunks (in memory only)."""

from __future__ import annotations

import csv
import io
import re
from html.parser import HTMLParser
from urllib.parse import urljoin, urlsplit

from api.hq.demo.ssrf import SsrfError, safe_fetch

MAX_PAGES = 5
MAX_UPLOAD_BYTES = 10 * 1024 * 1024
MAX_TOTAL_CHARS = 120_000
CHUNK_CHARS = 800
CHUNK_OVERLAP = 100
FILE_TYPES = {".pdf", ".csv", ".docx"}
_SKIP = {"script", "style", "noscript", "svg", "nav", "footer", "header", "form", "iframe"}


class IngestError(ValueError):
    pass


class _TextExtractor(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self.links: list[str] = []
        self._skip = 0

    def handle_starttag(self, tag, attrs):
        if tag in _SKIP:
            self._skip += 1
        if tag == "a":
            href = dict(attrs).get("href")
            if href:
                self.links.append(href)
        if tag in ("p", "br", "li", "h1", "h2", "h3", "h4", "tr", "div"):
            self.parts.append("\n")

    def handle_endtag(self, tag):
        if tag in _SKIP and self._skip:
            self._skip -= 1

    def handle_data(self, data):
        if not self._skip and data.strip():
            self.parts.append(data.strip() + " ")


def html_to_text(html: str) -> tuple[str, list[str]]:
    parser = _TextExtractor()
    parser.feed(html)
    text = re.sub(r"[ \t]+", " ", "".join(parser.parts))
    text = re.sub(r"\n\s*\n+", "\n", text).strip()
    return text, parser.links


def chunk_text(text: str, size: int = CHUNK_CHARS, overlap: int = CHUNK_OVERLAP) -> list[str]:
    text = re.sub(r"\s+", " ", text).strip()
    chunks, start = [], 0
    while start < len(text):
        end = min(len(text), start + size)
        if end < len(text):
            cut = text.rfind(". ", start + size // 2, end)
            end = cut + 1 if cut > 0 else end
        chunks.append(text[start:end].strip())
        if end >= len(text):
            break
        start = max(end - overlap, start + 1)
    return [c for c in chunks if c]


def _same_site(base: str, link: str) -> str | None:
    absolute = urljoin(base, link).split("#")[0]
    a, b = urlsplit(base), urlsplit(absolute)
    if b.scheme not in ("http", "https") or b.hostname != a.hostname:
        return None
    if re.search(r"\.(jpg|jpeg|png|gif|svg|webp|pdf|zip|mp4|css|js)$", b.path, re.I):
        return None
    return absolute


async def scrape_website(url: str, max_pages: int = MAX_PAGES) -> list[str]:
    """Same-site crawl of at most ``max_pages`` pages. Returns text chunks."""
    max_pages = min(max_pages, MAX_PAGES)
    queue, seen, texts = [url], set(), []
    total = 0
    while queue and len(seen) < max_pages and total < MAX_TOTAL_CHARS:
        target = queue.pop(0)
        if target in seen:
            continue
        seen.add(target)
        try:
            final, html = await safe_fetch(target)
        except SsrfError:
            if not seen - {target}:
                raise  # the first page must work
            continue
        text, links = html_to_text(html)
        if text:
            texts.append(text)
            total += len(text)
        for link in links:
            nxt = _same_site(final, link)
            if nxt and nxt not in seen and nxt not in queue:
                queue.append(nxt)
    if not texts:
        raise IngestError("No readable text found on that website")
    return chunk_text("\n".join(texts)[:MAX_TOTAL_CHARS])


def parse_upload(filename: str, data: bytes) -> list[str]:
    ext = "." + filename.rsplit(".", 1)[-1].lower() if "." in filename else ""
    if ext not in FILE_TYPES:
        raise IngestError("Only PDF, CSV and DOCX files are supported")
    if len(data) > MAX_UPLOAD_BYTES:
        raise IngestError("File is too large (10 MB max)")
    if ext == ".csv":
        text = _csv_text(data)
    elif ext == ".pdf":
        text = _pdf_text(data)
    else:
        text = _docx_text(data)
    text = text.strip()[:MAX_TOTAL_CHARS]
    if not text:
        raise IngestError("No readable text found in that file")
    return chunk_text(text)


def _csv_text(data: bytes) -> str:
    rows = list(csv.reader(io.StringIO(data.decode("utf-8-sig", errors="replace"))))
    if not rows:
        return ""
    header, lines = rows[0], []
    for row in rows[1:5000]:
        lines.append("; ".join(f"{h}: {v}" for h, v in zip(header, row) if v.strip()))
    return "\n".join(lines)


def _pdf_text(data: bytes) -> str:
    from pypdf import PdfReader

    try:
        reader = PdfReader(io.BytesIO(data))
        return "\n".join((page.extract_text() or "") for page in reader.pages[:100])
    except Exception as exc:  # noqa: BLE001
        raise IngestError("Could not read that PDF") from exc


def _docx_text(data: bytes) -> str:
    import docx

    try:
        document = docx.Document(io.BytesIO(data))
    except Exception as exc:  # noqa: BLE001
        raise IngestError("Could not read that DOCX") from exc
    parts = [p.text for p in document.paragraphs if p.text.strip()]
    for table in document.tables:
        for row in table.rows:
            parts.append("; ".join(c.text.strip() for c in row.cells if c.text.strip()))
    return "\n".join(parts)
