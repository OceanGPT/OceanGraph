from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
from datetime import datetime, timezone
from difflib import SequenceMatcher
import hashlib
import json
from pathlib import Path
import re
import shutil
import subprocess
from typing import Any, Dict, Iterable, List, Mapping, Optional, Sequence, Tuple
import xml.etree.ElementTree as ET

from .workspace import WorkspaceError, WorkspaceStore


DOCUMENT_SCHEMA_VERSION = "1.0"
PARSER_VERSION = "1.0"
DOCUMENTS_DIR = "documents"
DOCUMENT_FILE = "document.json"
SECTIONS_FILE = "sections.jsonl"
SPANS_FILE = "spans.jsonl"
TEXT_FILE = "extracted-text.txt"

_DOI = re.compile(r"\b10\.\d{4,9}/[-._;()/:A-Z0-9]+", re.IGNORECASE)
_SPACE = re.compile(r"\s+")
_NUMBERED_HEADING = re.compile(r"^\s*(?:\d+(?:\.\d+)*[.)]?|[IVX]+[.)])\s+(.+?)\s*$", re.IGNORECASE)
_CAPTION = re.compile(r"^\s*(fig(?:ure)?|table)\s*[.:]?\s*\d+", re.IGNORECASE)

_SECTION_TYPES = {
    "abstract": "abstract",
    "introduction": "introduction",
    "background": "introduction",
    "materials and methods": "methods",
    "material and methods": "methods",
    "methods": "methods",
    "methodology": "methods",
    "results": "results",
    "results and discussion": "results",
    "discussion": "discussion",
    "conclusion": "conclusion",
    "conclusions": "conclusion",
    "references": "references",
    "bibliography": "references",
    "acknowledgements": "back_matter",
    "acknowledgments": "back_matter",
}


class DocumentIngestError(ValueError):
    pass


@dataclass(frozen=True)
class TextBlock:
    text: str
    page: Optional[int]
    block_type: str = "paragraph"
    level: int = 1


@dataclass(frozen=True)
class ParsedDocument:
    metadata: Dict[str, Any]
    blocks: List[TextBlock]
    page_count: Optional[int]
    backend: str


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def stable_document_id(source_sha256: str) -> str:
    return f"DOC-{source_sha256[:20]}"


def _stable_id(prefix: str, *parts: object) -> str:
    payload = "\x1f".join(str(part) for part in parts)
    digest = hashlib.sha256(payload.encode("utf-8")).hexdigest()[:20]
    return f"{prefix}-{digest}"


class DocumentIngestor:
    def __init__(self, workspace_store: WorkspaceStore):
        self.workspace_store = workspace_store

    def ingest(
        self,
        workspace_id: str,
        input_path: Path,
        *,
        input_format: str = "auto",
        evidence_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        self.workspace_store.load(workspace_id)
        source_path = Path(input_path).expanduser().resolve()
        if not source_path.is_file():
            raise DocumentIngestError(f"Document input is not a file: {source_path}")
        source_sha256 = file_sha256(source_path)
        document_id = stable_document_id(source_sha256)
        workspace_dir = self.workspace_store.workspace_dir(workspace_id)
        document_dir = workspace_dir / DOCUMENTS_DIR / document_id
        document_path = document_dir / DOCUMENT_FILE
        if document_path.exists():
            existing = _read_json(document_path)
            if existing.get("source", {}).get("sha256") != source_sha256:
                raise DocumentIngestError(f"Document ID collision: {document_id}")
            return existing

        document_dir.mkdir(parents=True, exist_ok=False)
        created_at = utc_now_iso()
        selected_format = _detect_format(source_path, input_format)
        parser_name = f"oceangraph-document-ingestor/{PARSER_VERSION}"
        errors: List[Dict[str, Any]] = []
        backend = "unavailable"
        metadata: Dict[str, Any] = {"title": "", "authors": [], "doi": None}
        sections: List[Dict[str, Any]] = []
        spans: List[Dict[str, Any]] = []
        extracted_text = ""
        page_count: Optional[int] = None
        status = "failed"
        context_scope = "passage_only"
        alignment = {
            "status": "not_assessed",
            "method": None,
            "evidence_ids": [],
            "candidates": [],
            "reason": "Parsing did not complete.",
        }
        try:
            parsed = _parse_document(source_path, selected_format)
            backend = parsed.backend
            metadata = _normalize_metadata(parsed.metadata, parsed.blocks)
            page_count = parsed.page_count
            sections, spans, extracted_text = _structure_document(
                document_id, source_sha256, parsed.blocks
            )
            if not spans:
                raise DocumentIngestError("Parser returned no non-empty text spans.")
            alignment = self._align_evidence(
                workspace_id,
                metadata=metadata,
                evidence_id=evidence_id,
            )
            status = "success"
            context_scope = "user_fulltext"
        except Exception as exc:
            errors.append({
                "code": _error_code(exc),
                "message": str(exc) or exc.__class__.__name__,
                "exception_type": exc.__class__.__name__,
            })

        _write_jsonl(document_dir / SECTIONS_FILE, sections)
        _write_jsonl(document_dir / SPANS_FILE, spans)
        (document_dir / TEXT_FILE).write_text(extracted_text, encoding="utf-8")
        document = {
            "schema_version": DOCUMENT_SCHEMA_VERSION,
            "document_id": document_id,
            "workspace_id": workspace_id,
            "status": status,
            "context_scope": context_scope,
            "created_at": created_at,
            "source": {
                "input_type": selected_format,
                "source_path": str(source_path),
                "original_filename": source_path.name,
                "media_type": _media_type(selected_format),
                "size_bytes": source_path.stat().st_size,
                "sha256": source_sha256,
                "copied_into_workspace": False,
            },
            "metadata": metadata,
            "alignment": alignment,
            "parser": {
                "name": parser_name,
                "version": PARSER_VERSION,
                "backend": backend,
            },
            "page_count": page_count,
            "section_count": len(sections),
            "span_count": len(spans),
            "eligible_span_count": sum(bool(span["eligible_for_claims"]) for span in spans),
            "text_length": len(extracted_text),
            "text_sha256": hashlib.sha256(extracted_text.encode("utf-8")).hexdigest(),
            "artifacts": {
                "document": DOCUMENT_FILE,
                "sections": SECTIONS_FILE,
                "spans": SPANS_FILE,
                "extracted_text": TEXT_FILE,
            },
            "errors": errors,
        }
        _write_json(document_path, document)
        relative = f"{DOCUMENTS_DIR}/{document_id}"
        self.workspace_store.register_artifacts(
            workspace_id,
            {f"document_{document_id}": f"{relative}/{DOCUMENT_FILE}"},
        )
        self.workspace_store.append_event(
            workspace_id,
            "document_ingested",
            {
                "document_id": document_id,
                "status": status,
                "input_type": selected_format,
                "source_sha256": source_sha256,
                "section_count": len(sections),
                "span_count": len(spans),
                "context_scope": context_scope,
            },
        )
        return document

    def load(self, workspace_id: str, document_id: str) -> Dict[str, Any]:
        self.workspace_store.load(workspace_id)
        _validate_document_id(document_id)
        path = self.workspace_store.workspace_dir(workspace_id) / DOCUMENTS_DIR / document_id / DOCUMENT_FILE
        if not path.is_file():
            raise DocumentIngestError(f"Document not found: {document_id}")
        return _read_json(path)

    def list(self, workspace_id: str) -> List[Dict[str, Any]]:
        self.workspace_store.load(workspace_id)
        root = self.workspace_store.workspace_dir(workspace_id) / DOCUMENTS_DIR
        if not root.is_dir():
            return []
        documents = []
        for child in root.iterdir():
            path = child / DOCUMENT_FILE
            if not child.is_dir() or not path.is_file():
                continue
            document = _read_json(path)
            if document.get("workspace_id") != workspace_id:
                raise WorkspaceError(
                    f"Document workspace mismatch: {document.get('document_id')}"
                )
            documents.append(document)
        return sorted(
            documents,
            key=lambda value: (str(value.get("created_at") or ""), str(value.get("document_id") or "")),
        )

    def _align_evidence(
        self,
        workspace_id: str,
        *,
        metadata: Mapping[str, Any],
        evidence_id: Optional[str],
    ) -> Dict[str, Any]:
        ledger = self.workspace_store.read_evidence_ledger(workspace_id)
        items = ledger.get("items") or {}
        if evidence_id:
            if evidence_id not in items:
                raise DocumentIngestError(
                    f"Evidence ID is not present in Workspace {workspace_id}: {evidence_id}"
                )
            return {
                "status": "matched",
                "method": "user_confirmed",
                "evidence_ids": [evidence_id],
                "candidates": [],
                "reason": "User explicitly linked the document to Workspace evidence.",
            }

        doi = _normalize_doi(metadata.get("doi"))
        if doi:
            matches = [
                item_id
                for item_id, item in items.items()
                if doi in _evidence_dois(item)
            ]
            if matches:
                return {
                    "status": "matched",
                    "method": "doi_exact",
                    "evidence_ids": sorted(matches),
                    "candidates": [],
                    "reason": "Normalized DOI matched existing Workspace evidence.",
                }

        title = _normalize_title(metadata.get("title"))
        exact = [
            item_id
            for item_id, item in items.items()
            if title and _normalize_title(item.get("title")) == title
        ]
        if exact:
            return {
                "status": "matched",
                "method": "title_exact",
                "evidence_ids": sorted(exact),
                "candidates": [],
                "reason": "Normalized title matched existing Workspace evidence.",
            }

        candidates = []
        if title:
            for item_id, item in items.items():
                candidate_title = _normalize_title(item.get("title"))
                if not candidate_title:
                    continue
                score = SequenceMatcher(None, title, candidate_title).ratio()
                if score >= 0.84:
                    candidates.append({
                        "evidence_id": item_id,
                        "title": str(item.get("title") or ""),
                        "score": round(score, 4),
                    })
        candidates.sort(key=lambda value: (-value["score"], value["evidence_id"]))
        if candidates:
            return {
                "status": "candidate",
                "method": "title_similarity",
                "evidence_ids": [],
                "candidates": candidates[:5],
                "reason": "Title similarity is not treated as a confirmed link.",
            }
        return {
            "status": "unmatched",
            "method": None,
            "evidence_ids": [],
            "candidates": [],
            "reason": "No exact DOI/title match or strong title candidate was found.",
        }


def _parse_document(path: Path, input_format: str) -> ParsedDocument:
    if input_format == "pdf":
        return _parse_pdf(path)
    if input_format == "tei":
        return _parse_tei(path)
    if input_format == "json":
        return _parse_structured_json(path)
    raise DocumentIngestError(f"Unsupported input format: {input_format}")


def _detect_format(path: Path, requested: str) -> str:
    requested = str(requested or "auto").strip().lower()
    if requested not in {"auto", "pdf", "tei", "json"}:
        raise DocumentIngestError(f"Unsupported input format: {requested}")
    if requested != "auto":
        return requested
    suffix = path.suffix.lower()
    if suffix == ".pdf":
        return "pdf"
    if suffix in {".xml", ".tei"}:
        return "tei"
    if suffix == ".json":
        return "json"
    raise DocumentIngestError(
        f"Cannot infer document format from extension {suffix or '(none)'}."
    )


def _parse_pdf(path: Path) -> ParsedDocument:
    try:
        try:
            import pypdf as pdf_module  # type: ignore
        except ImportError:
            import PyPDF2 as pdf_module  # type: ignore
        reader = pdf_module.PdfReader(str(path))
        metadata_raw = reader.metadata or {}
        pages = []
        for index, page in enumerate(reader.pages, start=1):
            pages.append((index, page.extract_text() or ""))
        metadata = {
            "title": str(_metadata_value(metadata_raw, "/Title") or ""),
            "authors": _split_authors(_metadata_value(metadata_raw, "/Author")),
            "doi": None,
        }
        backend = f"{pdf_module.__name__}-{getattr(pdf_module, '__version__', 'unknown')}"
    except ImportError:
        executable = shutil.which("pdftotext")
        if not executable:
            raise DocumentIngestError(
                "PDF parsing requires pypdf/PyPDF2 or the pdftotext executable."
            )
        completed = subprocess.run(
            [executable, "-layout", str(path), "-"],
            capture_output=True,
            check=False,
            timeout=120,
        )
        if completed.returncode != 0:
            message = completed.stderr.decode("utf-8", errors="replace").strip()
            raise DocumentIngestError(f"pdftotext failed: {message or completed.returncode}")
        text = completed.stdout.decode("utf-8", errors="replace")
        raw_pages = text.split("\f")
        if raw_pages and not raw_pages[-1].strip():
            raw_pages.pop()
        pages = list(enumerate(raw_pages, start=1))
        metadata = {"title": "", "authors": [], "doi": None}
        backend = "pdftotext-layout"
    if not pages:
        raise DocumentIngestError("PDF contains no pages.")
    blocks = _blocks_from_pages(pages)
    all_text = "\n".join(text for _, text in pages)
    doi_match = _DOI.search(all_text)
    if doi_match:
        metadata["doi"] = _normalize_doi(doi_match.group(0))
    return ParsedDocument(metadata=metadata, blocks=blocks, page_count=len(pages), backend=backend)


def _metadata_value(metadata: Any, key: str) -> Any:
    if isinstance(metadata, Mapping):
        return metadata.get(key)
    return getattr(metadata, key.lstrip("/").lower(), None)


def _blocks_from_pages(pages: Sequence[Tuple[int, str]]) -> List[TextBlock]:
    split_pages = [(page, _nonempty_lines(text)) for page, text in pages]
    edge_lines: List[str] = []
    for _, lines in split_pages:
        if lines:
            edge_lines.extend((_edge_key(lines[0]), _edge_key(lines[-1])))
    repeated = {
        value
        for value, count in Counter(edge_lines).items()
        if value and count >= 2
    }
    blocks: List[TextBlock] = []
    for page, lines in split_pages:
        for index, line in enumerate(lines):
            edge = index in {0, len(lines) - 1}
            if edge and _edge_key(line) in repeated:
                blocks.append(TextBlock(line, page, "header_footer", 1))
                continue
            heading = _heading_type(line)
            if heading:
                blocks.append(TextBlock(line, page, "heading", _heading_level(line)))
            elif _CAPTION.match(line):
                kind = "figure_caption" if line.lower().lstrip().startswith("fig") else "table_caption"
                blocks.append(TextBlock(line, page, kind, 1))
            else:
                blocks.append(TextBlock(line, page, "paragraph", 1))
    return blocks


def _parse_structured_json(path: Path) -> ParsedDocument:
    value = _read_json(path)
    if not isinstance(value, Mapping):
        raise DocumentIngestError("Structured full text must be a JSON object.")
    metadata_raw = value.get("metadata")
    metadata_raw = metadata_raw if isinstance(metadata_raw, Mapping) else {}
    metadata = {
        "title": str(metadata_raw.get("title") or value.get("title") or ""),
        "authors": _normalize_authors(metadata_raw.get("authors") or value.get("authors")),
        "doi": _normalize_doi(metadata_raw.get("doi") or value.get("doi")) or None,
    }
    pages = value.get("pages")
    if not isinstance(pages, list) or not pages:
        raise DocumentIngestError("Structured full text requires a non-empty pages array.")
    blocks: List[TextBlock] = []
    seen_pages = []
    for index, page_value in enumerate(pages, start=1):
        if not isinstance(page_value, Mapping):
            raise DocumentIngestError(f"pages[{index - 1}] must be an object.")
        page_number = page_value.get("page", index)
        if not isinstance(page_number, int) or page_number < 1:
            raise DocumentIngestError(f"pages[{index - 1}].page must be a positive integer.")
        seen_pages.append(page_number)
        page_blocks = page_value.get("blocks")
        if page_blocks is None and isinstance(page_value.get("text"), str):
            blocks.extend(_blocks_from_pages([(page_number, str(page_value["text"]))]))
            continue
        if not isinstance(page_blocks, list):
            raise DocumentIngestError(f"pages[{index - 1}].blocks must be an array.")
        for block_index, block in enumerate(page_blocks):
            if isinstance(block, str):
                text = block
                block_type = "paragraph"
                level = 1
            elif isinstance(block, Mapping):
                text = str(block.get("text") or "")
                block_type = str(block.get("type") or "paragraph").strip().lower()
                level = int(block.get("level") or 1)
            else:
                raise DocumentIngestError(
                    f"pages[{index - 1}].blocks[{block_index}] must be a string or object."
                )
            text = _clean_text(text)
            if not text:
                continue
            if block_type not in {
                "heading", "paragraph", "figure_caption", "table_caption",
                "reference", "header_footer",
            }:
                raise DocumentIngestError(f"Unsupported structured block type: {block_type}")
            blocks.append(TextBlock(text, page_number, block_type, max(1, level)))
    return ParsedDocument(
        metadata=metadata,
        blocks=blocks,
        page_count=max(seen_pages) if seen_pages else None,
        backend="structured-json-1.0",
    )


def _parse_tei(path: Path) -> ParsedDocument:
    try:
        root = ET.parse(path).getroot()
    except ET.ParseError as exc:
        raise DocumentIngestError(f"Invalid TEI/XML: {exc}") from exc
    title = _first_element_text(root, "title")
    authors = []
    for author in _elements_by_local_name(root, "author"):
        text = _element_text(author)
        if text and text not in authors:
            authors.append(text)
    doi = None
    for idno in _elements_by_local_name(root, "idno"):
        kind = str(idno.attrib.get("type") or "").lower()
        text = _element_text(idno)
        if kind == "doi" or _DOI.search(text):
            doi = _normalize_doi(text)
            if doi:
                break
    blocks: List[TextBlock] = []
    page: Optional[int] = None

    def visit(element: ET.Element, *, in_references: bool = False) -> None:
        nonlocal page
        tag = _local_name(element.tag)
        if tag == "pb":
            raw = str(element.attrib.get("n") or "").strip()
            page = int(raw) if raw.isdigit() else page
            return
        if tag == "head":
            text = _element_text(element)
            if text:
                blocks.append(TextBlock(text, page, "heading", 1))
            return
        if tag in {"p", "ab"}:
            text = _element_text(element)
            if text:
                blocks.append(TextBlock(text, page, "reference" if in_references else "paragraph", 1))
            return
        if tag in {"bibl", "biblStruct"}:
            text = _element_text(element)
            if text:
                blocks.append(TextBlock(text, page, "reference", 1))
            return
        if tag in {"figDesc", "figure"}:
            text = _element_text(element)
            if text:
                blocks.append(TextBlock(text, page, "figure_caption", 1))
            return
        if tag in {"table", "row"}:
            text = _element_text(element)
            if text:
                blocks.append(TextBlock(text, page, "table_caption", 1))
            return
        references = in_references or tag == "listBibl"
        if tag == "listBibl":
            blocks.append(TextBlock("References", page, "heading", 1))
        for child in list(element):
            visit(child, in_references=references)

    body = next(iter(_elements_by_local_name(root, "body")), None)
    back = next(iter(_elements_by_local_name(root, "back")), None)
    if body is not None:
        visit(body)
    if back is not None:
        visit(back)
    if not blocks:
        raise DocumentIngestError("TEI/XML contains no supported body text.")
    pages = [block.page for block in blocks if block.page is not None]
    return ParsedDocument(
        metadata={"title": title, "authors": authors, "doi": doi},
        blocks=blocks,
        page_count=max(pages) if pages else None,
        backend="xml.etree.ElementTree",
    )


def _structure_document(
        document_id: str,
        source_sha256: str,
        blocks: Sequence[TextBlock],
) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]], str]:
    sections: List[Dict[str, Any]] = []
    spans: List[Dict[str, Any]] = []
    text_parts: List[str] = []
    cursor = 0
    current: Optional[Dict[str, Any]] = None

    def start_section(title: str, section_type: str, level: int) -> Dict[str, Any]:
        ordinal = len(sections) + 1
        section_id = _stable_id("SEC", document_id, ordinal, _normalize_title(title))
        section = {
            "schema_version": DOCUMENT_SCHEMA_VERSION,
            "section_id": section_id,
            "document_id": document_id,
            "ordinal": ordinal,
            "title": title,
            "section_type": section_type,
            "level": level,
            "page_start": None,
            "page_end": None,
            "char_start": None,
            "char_end": None,
            "span_ids": [],
            "excluded_from_claims": section_type in {"references", "back_matter"},
        }
        sections.append(section)
        return section

    for block_ordinal, block in enumerate(blocks, start=1):
        text = _clean_text(block.text)
        if not text:
            continue
        if block.block_type == "heading":
            current = start_section(
                text,
                _heading_type(text) or "body",
                max(1, block.level),
            )
            span_type = "heading"
        else:
            if current is None:
                current = start_section("Front matter", "front_matter", 1)
            span_type = block.block_type
            if current["section_type"] == "references" and span_type == "paragraph":
                span_type = "reference"
        if text_parts:
            text_parts.append("\n")
            cursor += 1
        char_start = cursor
        text_parts.append(text)
        cursor += len(text)
        char_end = cursor
        eligible = (
            span_type == "paragraph"
            and current["section_type"] not in {"references", "back_matter"}
        )
        span_id = _stable_id(
            "SPAN", document_id, current["section_id"], block_ordinal,
            block.page, char_start, text,
        )
        span = {
            "schema_version": DOCUMENT_SCHEMA_VERSION,
            "span_id": span_id,
            "document_id": document_id,
            "section_id": current["section_id"],
            "ordinal": len(spans) + 1,
            "span_type": span_type,
            "text": text,
            "page_start": block.page,
            "page_end": block.page,
            "char_start": char_start,
            "char_end": char_end,
            "eligible_for_claims": eligible,
            "provenance": {
                "source_sha256": source_sha256,
                "parser_version": PARSER_VERSION,
                "locator": {
                    "page": block.page,
                    "char_start": char_start,
                    "char_end": char_end,
                },
            },
        }
        spans.append(span)
        current["span_ids"].append(span_id)
        current["char_start"] = (
            char_start if current["char_start"] is None else current["char_start"]
        )
        current["char_end"] = char_end
        if block.page is not None:
            current["page_start"] = (
                block.page if current["page_start"] is None else min(current["page_start"], block.page)
            )
            current["page_end"] = (
                block.page if current["page_end"] is None else max(current["page_end"], block.page)
            )
    return sections, spans, "".join(text_parts)


def _normalize_metadata(metadata: Mapping[str, Any], blocks: Sequence[TextBlock]) -> Dict[str, Any]:
    title = _clean_text(str(metadata.get("title") or ""))
    if not title:
        title = next(
            (
                _clean_text(block.text)
                for block in blocks
                if block.block_type == "paragraph" and 3 <= len(_clean_text(block.text)) <= 300
            ),
            "",
        )
    doi = _normalize_doi(metadata.get("doi"))
    if not doi:
        for block in blocks:
            match = _DOI.search(block.text)
            if match:
                doi = _normalize_doi(match.group(0))
                break
    return {
        "title": title,
        "authors": _normalize_authors(metadata.get("authors")),
        "doi": doi or None,
    }


def _heading_type(text: str) -> Optional[str]:
    normalized = _normalize_heading(text)
    if normalized in _SECTION_TYPES:
        return _SECTION_TYPES[normalized]
    match = _NUMBERED_HEADING.match(text)
    if match and _normalize_heading(match.group(1)) in _SECTION_TYPES:
        return _SECTION_TYPES[_normalize_heading(match.group(1))]
    return None


def _heading_level(text: str) -> int:
    match = re.match(r"^\s*(\d+(?:\.\d+)*)", text)
    return min(6, match.group(1).count(".") + 1) if match else 1


def _normalize_heading(text: str) -> str:
    text = _NUMBERED_HEADING.sub(lambda match: match.group(1), text)
    return _SPACE.sub(" ", text.strip().lower().rstrip(":."))


def _normalize_title(value: Any) -> str:
    text = _clean_text(str(value or "")).casefold()
    return re.sub(r"[^\w]+", " ", text, flags=re.UNICODE).strip()


def _normalize_doi(value: Any) -> str:
    text = str(value or "").strip()
    text = re.sub(r"^(?:https?://(?:dx\.)?doi\.org/|doi\s*:\s*)", "", text, flags=re.IGNORECASE)
    match = _DOI.search(text)
    return match.group(0).rstrip(".,;)").lower() if match else ""


def _evidence_dois(item: Any) -> set[str]:
    values: set[str] = set()
    if isinstance(item, Mapping):
        for key, value in item.items():
            if str(key).lower() in {"doi", "doi_url", "url", "link"}:
                normalized = _normalize_doi(value)
                if normalized:
                    values.add(normalized)
            values.update(_evidence_dois(value))
    elif isinstance(item, list):
        for value in item:
            values.update(_evidence_dois(value))
    return values


def _normalize_authors(value: Any) -> List[str]:
    if value is None:
        return []
    if isinstance(value, str):
        return _split_authors(value)
    if isinstance(value, list):
        return [_clean_text(str(item)) for item in value if _clean_text(str(item))]
    return [_clean_text(str(value))] if _clean_text(str(value)) else []


def _split_authors(value: Any) -> List[str]:
    text = _clean_text(str(value or ""))
    if not text:
        return []
    values = re.split(r"\s*(?:;|\band\b)\s*", text)
    return [value for value in values if value]


def _elements_by_local_name(root: ET.Element, name: str) -> Iterable[ET.Element]:
    for element in root.iter():
        if _local_name(element.tag) == name:
            yield element


def _first_element_text(root: ET.Element, name: str) -> str:
    for element in _elements_by_local_name(root, name):
        text = _element_text(element)
        if text:
            return text
    return ""


def _element_text(element: ET.Element) -> str:
    return _clean_text(" ".join(element.itertext()))


def _local_name(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def _nonempty_lines(text: str) -> List[str]:
    return [_clean_text(line) for line in str(text).splitlines() if _clean_text(line)]


def _edge_key(text: str) -> str:
    return re.sub(r"\d+", "#", _clean_text(text).casefold())


def _clean_text(text: str) -> str:
    return _SPACE.sub(" ", str(text or "")).strip()


def _media_type(input_format: str) -> str:
    return {
        "pdf": "application/pdf",
        "tei": "application/tei+xml",
        "json": "application/json",
    }[input_format]


def _error_code(exc: Exception) -> str:
    if isinstance(exc, DocumentIngestError):
        return "document_ingest_error"
    if isinstance(exc, ET.ParseError):
        return "xml_parse_error"
    return "parser_error"


def _validate_document_id(document_id: str) -> None:
    if not re.fullmatch(r"DOC-[a-f0-9]{20}", str(document_id)):
        raise DocumentIngestError(f"Invalid document ID: {document_id}")


def _read_json(path: Path) -> Any:
    with path.open("r", encoding="utf-8") as handle:
        return json.load(handle)


def _write_json(path: Path, value: Any) -> None:
    with path.open("x", encoding="utf-8") as handle:
        json.dump(value, handle, ensure_ascii=False, indent=2, sort_keys=True)
        handle.write("\n")


def _write_jsonl(path: Path, values: Sequence[Mapping[str, Any]]) -> None:
    with path.open("x", encoding="utf-8") as handle:
        for value in values:
            handle.write(json.dumps(value, ensure_ascii=False, sort_keys=True) + "\n")
