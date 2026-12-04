"""Document extraction (.pdf, .txt, .md, .eml, .csv) and SSRF-safe public URL fetcher."""

from __future__ import annotations

import html
import io
import ipaddress
import re
import socket
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from pypdf import PdfReader

ALLOWED_EXTENSIONS: frozenset[str] = frozenset({".pdf", ".txt", ".md", ".eml", ".csv"})
MAX_UPLOAD_BYTES = 5 * 1024 * 1024  # 5 MB

_SCRIPT_STYLE_RE = re.compile(r"<(script|style|noscript)\b[^>]*>[\s\S]*?</\1>", re.IGNORECASE)
_HTML_TAG_RE = re.compile(r"<[^>]+>")
_TITLE_RE = re.compile(r"<title[^>]*>([\s\S]*?)</title>", re.IGNORECASE)
_WHITESPACE_RE = re.compile(r"[ \t]+")
_MULTI_NEWLINE_RE = re.compile(r"\n{3,}")


@dataclass(frozen=True)
class ParsedDocument:
    """Extracted text and metadata from an uploaded external document."""

    filename: str
    file_type: str
    page_count: int
    char_count: int
    word_count: int
    extracted_text: str


def build_sample_pdf_bytes(lines: list[str]) -> bytes:
    """Build a minimal valid single-page PDF in memory (handy for smoke tests)."""
    escaped = [
        line.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
        for line in lines
    ]
    text_ops = ["BT", "/F1 12 Tf", "50 740 Td", "16 TL"]
    for idx, line in enumerate(escaped):
        if idx == 0:
            text_ops.append(f"({line}) Tj")
        else:
            text_ops.append(f"T* ({line}) Tj")
    text_ops.append("ET")
    stream_bytes = "\n".join(text_ops).encode("latin-1", errors="replace")

    objects = [
        b"1 0 obj\n<< /Type /Catalog /Pages 2 0 R >>\nendobj\n",
        b"2 0 obj\n<< /Type /Pages /Kids [3 0 R] /Count 1 >>\nendobj\n",
        b"3 0 obj\n<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
        b"/Contents 4 0 R /Resources << /Font << /F1 5 0 R >> >> >>\nendobj\n",
        (
            f"4 0 obj\n<< /Length {len(stream_bytes)} >>\nstream\n".encode("ascii")
            + stream_bytes
            + b"\nendstream\nendobj\n"
        ),
        b"5 0 obj\n<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>\nendobj\n",
    ]

    buf = io.BytesIO()
    buf.write(b"%PDF-1.4\n")
    offsets = [0]
    for obj in objects:
        offsets.append(buf.tell())
        buf.write(obj)
    xref_pos = buf.tell()
    buf.write(f"xref\n0 {len(objects) + 1}\n".encode("ascii"))
    buf.write(b"0000000000 65535 f \n")
    for off in offsets[1:]:
        buf.write(f"{off:010d} 00000 n \n".encode("ascii"))
    buf.write(
        f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref_pos}\n%%EOF\n".encode(
            "ascii"
        )
    )
    return buf.getvalue()


def extract_text_from_bytes(filename: str, content: bytes) -> ParsedDocument:
    """Validate and extract readable text from an uploaded PDF or text/email file."""
    if not content:
        raise ValueError("Uploaded file is empty.")
    if len(content) > MAX_UPLOAD_BYTES:
        raise ValueError("Uploaded file exceeds the 5 MB size limit.")

    safe_name = Path(filename or "upload.txt").name
    ext = Path(safe_name).suffix.lower()
    if ext not in ALLOWED_EXTENSIONS:
        allowed = ", ".join(sorted(ALLOWED_EXTENSIONS))
        raise ValueError(f"Unsupported file type '{ext}'. Allowed types: {allowed}")

    if ext == ".pdf":
        try:
            reader = PdfReader(io.BytesIO(content))
            if reader.is_encrypted:
                raise ValueError("Encrypted/password-protected PDFs cannot be parsed.")
            pages: list[str] = []
            for idx, page in enumerate(reader.pages, start=1):
                page_text = (page.extract_text() or "").strip()
                if page_text:
                    pages.append(f"[Page {idx}]\n{page_text}" if len(reader.pages) > 1 else page_text)
            extracted = "\n\n".join(pages).strip()
            page_count = len(reader.pages)
        except ValueError:
            raise
        except Exception as exc:
            raise ValueError(f"Failed to parse PDF '{safe_name}': {exc}") from exc

        if not extracted:
            raise ValueError(
                f"No selectable text could be extracted from '{safe_name}' (may be scanned images)."
            )
    else:
        extracted = content.decode("utf-8", errors="replace").strip()
        page_count = 1
        if not extracted:
            raise ValueError(f"File '{safe_name}' contains no readable text.")

    words = extracted.split()
    return ParsedDocument(
        filename=safe_name,
        file_type=ext.lstrip("."),
        page_count=page_count,
        char_count=len(extracted),
        word_count=len(words),
        extracted_text=extracted,
    )


def _assert_public_url(url: str) -> str:
    cleaned = url.strip()
    parsed = urlparse(cleaned)
    if parsed.scheme not in {"http", "https"} or not parsed.hostname:
        raise ValueError("Only valid http:// or https:// public URLs are allowed.")

    host = parsed.hostname.lower()
    if host in {"localhost", "localhost.localdomain"}:
        raise ValueError("Blocked local/private hostname.")

    try:
        addr_infos = socket.getaddrinfo(host, None)
    except OSError as exc:
        raise ValueError(f"Could not resolve hostname '{host}': {exc}") from exc

    for info in addr_infos:
        ip_str = info[4][0]
        ip_obj = ipaddress.ip_address(ip_str)
        if (
            ip_obj.is_private
            or ip_obj.is_loopback
            or ip_obj.is_link_local
            or ip_obj.is_multicast
            or ip_obj.is_reserved
        ):
            raise ValueError(f"Blocked non-public IP target '{ip_str}' (SSRF protection).")

    return cleaned


def html_to_readable_text(raw_html: str, max_chars: int = 12000) -> tuple[str, str]:
    """Strip scripts/styles/tags from HTML and return (title, clean_text)."""
    title_match = _TITLE_RE.search(raw_html)
    title = html.unescape(_HTML_TAG_RE.sub("", title_match.group(1))).strip() if title_match else ""
    no_scripts = _SCRIPT_STYLE_RE.sub(" ", raw_html)
    with_breaks = re.sub(r"</(?:p|div|li|h[1-6]|tr|br)[^>]*>", "\n", no_scripts, flags=re.IGNORECASE)
    stripped = html.unescape(_HTML_TAG_RE.sub(" ", with_breaks))
    lines = [_WHITESPACE_RE.sub(" ", line).strip() for line in stripped.splitlines()]
    cleaned = _MULTI_NEWLINE_RE.sub("\n\n", "\n".join(line for line in lines if line)).strip()
    return title, cleaned[:max_chars]


def fetch_public_url_text(url: str, max_chars: int = 12000) -> dict[str, Any]:
    """Safely fetch and extract plain text from a public web page (SSRF-protected)."""
    safe_url = _assert_public_url(url)
    req = urllib.request.Request(
        safe_url,
        headers={"User-Agent": "PromptShield-Gateway/1.0 (+https://github.com/lovakumar12/PromptShield-AI)"},
    )
    with urllib.request.urlopen(req, timeout=8) as resp:
        raw_bytes = resp.read(250_000)
        content_type = resp.headers.get("Content-Type", "")
    decoded = raw_bytes.decode("utf-8", errors="replace")
    if "html" in content_type.lower() or "<html" in decoded[:500].lower():
        title, text = html_to_readable_text(decoded, max_chars=max_chars)
    else:
        title, text = "", decoded.strip()[:max_chars]
    return {
        "url": safe_url,
        "title": title or safe_url,
        "char_count": len(text),
        "content": text,
    }


if __name__ == "__main__":
    import json

    pdf_bytes = build_sample_pdf_bytes(
        [
            "Quarterly Board Summary - Valid External PDF",
            "Revenue grew 18 percent year over year across enterprise accounts.",
        ]
    )
    parsed = extract_text_from_bytes("board_summary.pdf", pdf_bytes)
    print("=== Document Parser Smoke Test ===")
    print(
        json.dumps(
            {
                "filename": parsed.filename,
                "file_type": parsed.file_type,
                "page_count": parsed.page_count,
                "char_count": parsed.char_count,
                "word_count": parsed.word_count,
                "extracted_text": parsed.extracted_text,
            },
            indent=2,
        )
    )
