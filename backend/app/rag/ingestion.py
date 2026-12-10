import re
from io import BytesIO

from pypdf import PdfReader

MAX_PDF_BYTES = 10 * 1024 * 1024
MAX_PDF_PAGES = 200
MAX_DOCUMENT_CHUNKS = 400
CHUNK_CHARACTERS = 1800
CHUNK_OVERLAP = 240


def extract_pdf_pages(content: bytes) -> list[tuple[int, str]]:
    if not content.startswith(b"%PDF-"):
        raise ValueError("The uploaded file is not a valid PDF.")
    reader = PdfReader(BytesIO(content), strict=False)
    if reader.is_encrypted:
        raise ValueError("Password-protected PDFs are not supported.")
    if len(reader.pages) > MAX_PDF_PAGES:
        raise ValueError(f"PDFs are limited to {MAX_PDF_PAGES} pages.")

    pages: list[tuple[int, str]] = []
    for page_number, page in enumerate(reader.pages, start=1):
        text = re.sub(r"\s+", " ", page.extract_text() or "").strip()
        pages.append((page_number, text))
    if not any(text for _, text in pages):
        raise ValueError("No selectable text was found. Scanned PDFs need OCR before upload.")
    return pages


def chunk_pdf_pages(pages: list[tuple[int, str]]) -> list[tuple[int, int, str]]:
    chunks: list[tuple[int, int, str]] = []
    for page_number, text in pages:
        start = 0
        while start < len(text):
            end = min(start + CHUNK_CHARACTERS, len(text))
            if end < len(text):
                word_boundary = text.rfind(" ", start + CHUNK_CHARACTERS // 2, end)
                if word_boundary > start:
                    end = word_boundary
            chunk = text[start:end].strip()
            if chunk:
                chunks.append((len(chunks), page_number, chunk))
                if len(chunks) > MAX_DOCUMENT_CHUNKS:
                    raise ValueError(f"PDFs are limited to {MAX_DOCUMENT_CHUNKS} text chunks.")
            if end >= len(text):
                break
            start = max(start + 1, end - CHUNK_OVERLAP)
    return chunks
