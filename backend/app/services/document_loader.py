import hashlib
import io
from pathlib import Path
from zipfile import BadZipFile, ZipFile

from docx import Document
from docx.opc.exceptions import PackageNotFoundError
from docx.oxml.exceptions import InvalidXmlError
from lxml.etree import XMLSyntaxError
from pypdf import PdfReader
from pypdf.errors import PyPdfError

from backend.app.models.domain import LoadedDocument


class DocumentLoadError(Exception):
    """Raised when a supported corpus document cannot be read safely."""


class NoDocumentsFoundError(Exception):
    """Raised when the configured corpus contains no supported documents."""


class DocumentLoader:
    tenants_dirname = "_tenants"
    supported_suffixes = {".txt", ".pdf", ".docx"}

    def __init__(self, documents_dir: Path, max_document_bytes: int) -> None:
        self.documents_dir = documents_dir
        self.max_document_bytes = max_document_bytes

    def load_all(self) -> list[LoadedDocument]:
        if not self.documents_dir.exists() or not self.documents_dir.is_dir():
            raise DocumentLoadError("The configured documents directory is unavailable.")

        documents: list[LoadedDocument] = []
        documents_root = self.documents_dir.resolve()
        paths = sorted(
            path
            for path in self.documents_dir.rglob("*")
            if path.is_file()
            and path.suffix.lower() in self.supported_suffixes
            # Other tenants' private corpora live below the shared root; never index them here.
            and path.relative_to(self.documents_dir).parts[0] != self.tenants_dirname
        )
        for path in paths:
            relative_path = path.relative_to(self.documents_dir).as_posix()
            try:
                if path.is_symlink() or documents_root not in path.resolve().parents:
                    raise DocumentLoadError("Symbolic-link documents are not accepted.")
                if path.stat().st_size > self.max_document_bytes:
                    raise DocumentLoadError(
                        f"Document exceeds the configured size limit: {relative_path}"
                    )
                text = self._read_text(
                    path,
                    max_uncompressed_bytes=min(
                        self.max_document_bytes * 20,
                        100 * 1024 * 1024,
                    ),
                )
            except (
                OSError,
                UnicodeDecodeError,
                PyPdfError,
                BadZipFile,
                InvalidXmlError,
                PackageNotFoundError,
                XMLSyntaxError,
                KeyError,
                ValueError,
            ) as exc:
                raise DocumentLoadError(f"Unable to read corpus document: {relative_path}") from exc

            if not text.strip():
                continue
            document_id = hashlib.sha256(relative_path.encode("utf-8")).hexdigest()[:16]
            documents.append(
                LoadedDocument(
                    document_id=document_id,
                    source_path=relative_path,
                    text=text,
                )
            )
        return documents

    @staticmethod
    def _read_text(path: Path, *, max_uncompressed_bytes: int = 100 * 1024 * 1024) -> str:
        if path.suffix.lower() == ".txt":
            return path.read_text(encoding="utf-8")
        if path.suffix.lower() == ".pdf":
            reader = PdfReader(str(path))
            return "\n".join(page.extract_text() or "" for page in reader.pages)

        with ZipFile(path) as archive:
            if (
                "word/document.xml" not in archive.namelist()
                or sum(item.file_size for item in archive.infolist()) > max_uncompressed_bytes
            ):
                raise DocumentLoadError("The DOCX archive is invalid or too large to expand.")
        document = Document(io.BytesIO(path.read_bytes()))
        paragraphs = [paragraph.text for paragraph in document.paragraphs]
        paragraphs.extend(
            cell.text for table in document.tables for row in table.rows for cell in row.cells
        )
        return "\n".join(paragraphs)
