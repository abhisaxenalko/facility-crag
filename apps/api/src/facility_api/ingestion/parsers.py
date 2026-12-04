"""Turns raw files into Markdown-like text with page markers.

Azure AI Document Intelligence's `prebuilt-layout` model handles PDF (including scans), DOCX,
PPTX, XLSX, HTML and images (JPG/PNG/TIFF/BMP/HEIF), with OCR, tables and reading order, and can
output Markdown. Plain-text formats are decoded directly."""

import csv
import io
import json
from dataclasses import dataclass, field
from pathlib import PurePath
from typing import Protocol

TEXT_EXTS = {"txt", "md", "csv", "json", "xml", "html", "htm"}
DOCINTEL_EXTS = {"pdf", "docx", "pptx", "xlsx", "jpg", "jpeg", "png", "tif", "tiff", "bmp", "heic", "heif"}
LEGACY_OFFICE_EXTS = {
    "doc",
    "xls",
    "xlsm",
    "ppt",
    "rtf",
    "msg",
    "eml",
}  # need conversion first (see Converter)
SUPPORTED_EXTS = TEXT_EXTS | DOCINTEL_EXTS | LEGACY_OFFICE_EXTS


class UnsupportedFile(Exception):
    pass


@dataclass(slots=True)
class ParsedPage:
    number: int | None
    markdown: str


@dataclass(slots=True)
class ParsedDocument:
    pages: list[ParsedPage]
    kind: str  # "document" | "spreadsheet" | "presentation" | "image" | "text"
    warnings: list[str] = field(default_factory=list)


def ext_of(name: str) -> str:
    return PurePath(name).suffix.lower().lstrip(".")


def kind_of(ext: str) -> str:
    if ext in {"xlsx", "xls", "xlsm", "csv"}:
        return "spreadsheet"
    if ext in {"pptx", "ppt"}:
        return "presentation"
    if ext in {"jpg", "jpeg", "png", "tif", "tiff", "bmp", "heic", "heif"}:
        return "image"
    if ext in TEXT_EXTS:
        return "text"
    return "document"


class Parser(Protocol):
    async def parse(self, file_name: str, data: bytes) -> ParsedDocument: ...


def parse_text(file_name: str, data: bytes) -> ParsedDocument:
    ext = ext_of(file_name)
    text = data.decode("utf-8-sig", errors="replace")
    if ext == "csv":
        rows = list(csv.reader(io.StringIO(text)))
        if rows:
            header, *body = rows
            md = "| " + " | ".join(header) + " |\n|" + "---|" * len(header) + "\n"
            md += "\n".join("| " + " | ".join(r) + " |" for r in body)
            text = md
    elif ext == "json":
        text = "```json\n" + json.dumps(json.loads(text), indent=2)[:200_000] + "\n```"
    return ParsedDocument(pages=[ParsedPage(None, text)], kind=kind_of(ext))


class LocalParser:
    """Dev-mode parser: text formats, plus the text layer of PDFs (no OCR). Other binary
    formats need Document Intelligence."""

    async def parse(self, file_name: str, data: bytes) -> ParsedDocument:
        ext = ext_of(file_name)
        if ext in TEXT_EXTS:
            return parse_text(file_name, data)
        if ext == "pdf":
            from facility_api.imaging.images import pdf_page_texts

            pages = [ParsedPage(n, text) for n, text in pdf_page_texts(data, 1000) if text.strip()]
            if pages:
                return ParsedDocument(pages=pages, kind="document")
        if ext in SUPPORTED_EXTS:
            return ParsedDocument(
                pages=[
                    ParsedPage(
                        None, f"# {PurePath(file_name).stem}\n\n(Binary content not extracted in local mode.)"
                    )
                ],
                kind=kind_of(ext),
                warnings=["local mode: binary content not extracted"],
            )
        raise UnsupportedFile(ext)


class DocumentIntelligenceParser:
    def __init__(self, endpoint: str, credential: object) -> None:
        from azure.ai.documentintelligence.aio import DocumentIntelligenceClient

        self._client = DocumentIntelligenceClient(endpoint, credential)  # type: ignore[arg-type]

    async def parse(self, file_name: str, data: bytes) -> ParsedDocument:
        from azure.ai.documentintelligence.models import DocumentContentFormat

        ext = ext_of(file_name)
        if ext in TEXT_EXTS:
            return parse_text(file_name, data)
        if ext in LEGACY_OFFICE_EXTS:
            # TODO(Phase 3): convert legacy Office/email with a LibreOffice sidecar job, then re-parse.
            raise UnsupportedFile(f"{ext} requires conversion (not yet enabled)")
        if ext not in DOCINTEL_EXTS:
            raise UnsupportedFile(ext)

        poller = await self._client.begin_analyze_document(
            "prebuilt-layout",
            body=io.BytesIO(data),
            output_content_format=DocumentContentFormat.MARKDOWN,
            content_type="application/octet-stream",
        )
        result = await poller.result()
        content = result.content or ""
        pages: list[ParsedPage] = []
        for page in result.pages or []:
            spans = page.spans or []
            text = "".join(content[s.offset : s.offset + s.length] for s in spans)
            pages.append(ParsedPage(page.page_number, text))
        if not pages:
            pages = [ParsedPage(None, content)]
        warnings = []
        if kind_of(ext) == "image" and len(content.strip()) < 20:
            warnings.append(
                "Little text found in image; consider a vision caption or a higher-resolution scan"
            )
        return ParsedDocument(pages=pages, kind=kind_of(ext), warnings=warnings)
