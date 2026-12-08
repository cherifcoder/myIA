"""Lecture locale de fichiers et préparation du contexte pour le modèle.

Les formats texte/CSV/JSON sont pris en charge nativement. PDF, Excel et Word
nécessitent respectivement ``pypdf``, ``openpyxl`` et ``python-docx`` ; si une
dépendance optionnelle manque, l'application affiche un message explicite au
lieu de planter.
"""

from __future__ import annotations

import csv
import io
import json
from dataclasses import dataclass
from pathlib import Path
from typing import Sequence

TEXT_EXTENSIONS = {
    ".txt",
    ".json",
    ".md",
    ".markdown",
    ".py",
    ".log",
    ".ini",
    ".cfg",
    ".yaml",
    ".yml",
    ".toml",
    ".xml",
    ".html",
    ".htm",
    ".css",
    ".js",
    ".ts",
    ".sql",
    ".bat",
    ".ps1",
    ".sh",
}
CSV_EXTENSIONS = {".csv", ".tsv"}
OFFICE_EXTENSIONS = {".pdf", ".xlsx", ".xlsm", ".docx"}
SUPPORTED_EXTENSIONS = TEXT_EXTENSIONS | CSV_EXTENSIONS | OFFICE_EXTENSIONS

MAX_FILE_BYTES = 25 * 1024 * 1024  # garde-fou anti-fichier géant
MAX_CSV_ROWS = 300
MAX_SHEET_ROWS = 300
MAX_PDF_PAGES = 200


class FileLoadError(RuntimeError):
    """Erreur de lecture destinée à être affichée à l'utilisateur."""


@dataclass
class LoadedFile:
    path: Path
    name: str
    size: int
    kind: str
    text: str
    truncated: bool = False
    note: str = ""

    @property
    def display_size(self) -> str:
        return human_size(self.size)


def human_size(num: int) -> str:
    value = float(max(0, num))
    for unit in ("o", "Ko", "Mo", "Go"):
        if value < 1024 or unit == "Go":
            if unit == "o":
                return f"{value:.0f} o"
            return f"{value:.1f} {unit}"
        value /= 1024
    return f"{value:.1f} Go"


def decode_bytes(data: bytes) -> str:
    """Décode un fichier texte en essayant les encodages les plus courants."""

    if data.startswith(b"\xef\xbb\xbf"):
        return data.decode("utf-8-sig", errors="replace")
    for encoding in ("utf-8", "cp1252", "latin-1"):
        try:
            return data.decode(encoding)
        except UnicodeDecodeError:
            continue
    return data.decode("utf-8", errors="replace")


def truncate_middle(text: str, max_chars: int) -> tuple[str, bool]:
    """Conserve le début et la fin d'un texte pour respecter un budget."""

    if max_chars <= 0 or len(text) <= max_chars:
        return text, False
    omitted = len(text) - max_chars
    marker = f"\n\n[... {omitted} caractères omis pour respecter la limite ...]\n\n"
    available = max(40, max_chars - len(marker))
    head = int(available * 0.7)
    tail = available - head
    return text[:head] + marker + text[-tail:], True


def _csv_preview(text: str) -> str:
    sample = text[:65536]
    try:
        dialect = csv.Sniffer().sniff(sample, delimiters=",;\t|")
        delimiter = dialect.delimiter
    except csv.Error:
        delimiter = ","

    reader = csv.reader(io.StringIO(text), delimiter=delimiter)
    lines: list[str] = []
    try:
        for index, row in enumerate(reader):
            if index >= MAX_CSV_ROWS:
                lines.append(
                    f"[... lignes suivantes omises (aperçu limité à {MAX_CSV_ROWS} lignes) ...]"
                )
                break
            lines.append("\t".join((cell or "").strip() for cell in row))
    except csv.Error:
        return text
    return "\n".join(lines)


def _json_preview(text: str) -> str:
    try:
        data = json.loads(text)
    except ValueError:
        return text
    try:
        return json.dumps(data, ensure_ascii=False, indent=2)
    except (TypeError, ValueError):
        return text


def _read_textual(path: Path, extension: str) -> tuple[str, str, str]:
    data = path.read_bytes()
    text = decode_bytes(data)
    if extension in CSV_EXTENSIONS:
        return _csv_preview(text), "CSV", ""
    if extension == ".json":
        return _json_preview(text), "JSON", ""
    return text, "Texte", ""


def _read_pdf(path: Path) -> tuple[str, str, str]:
    try:
        from pypdf import PdfReader
    except ImportError as exc:
        raise FileLoadError(
            "Lecture PDF indisponible : installez la dépendance « pypdf » "
            "(pip install pypdf) puis relancez l'application."
        ) from exc

    try:
        reader = PdfReader(str(path))
        if getattr(reader, "is_encrypted", False):
            try:
                reader.decrypt("")
            except Exception as exc:  # noqa: BLE001
                raise FileLoadError("PDF protégé par un mot de passe.") from exc

        page_count = len(reader.pages)
        chunks: list[str] = []
        for number, page in enumerate(reader.pages, start=1):
            if number > MAX_PDF_PAGES:
                chunks.append(f"[... pages suivantes omises (limite {MAX_PDF_PAGES}) ...]")
                break
            try:
                content = page.extract_text() or ""
            except Exception:  # noqa: BLE001 - une page cassée ne doit pas bloquer le reste
                content = ""
            chunks.append(f"--- Page {number} ---\n{content.strip()}")
        text = "\n\n".join(chunks).strip()
    except FileLoadError:
        raise
    except Exception as exc:  # noqa: BLE001
        raise FileLoadError(f"PDF illisible : {exc}") from exc

    if not text:
        raise FileLoadError(
            "Aucun texte extractible de ce PDF (document probablement scanné). "
            "Un OCR serait nécessaire."
        )
    return text, "PDF", f"{page_count} page(s)"


def _read_xlsx(path: Path) -> tuple[str, str, str]:
    try:
        import openpyxl
    except ImportError as exc:
        raise FileLoadError(
            "Lecture Excel indisponible : installez la dépendance « openpyxl » "
            "(pip install openpyxl) puis relancez l'application."
        ) from exc

    try:
        workbook = openpyxl.load_workbook(str(path), read_only=True, data_only=True)
    except Exception as exc:  # noqa: BLE001
        raise FileLoadError(f"Classeur Excel illisible : {exc}") from exc

    try:
        chunks: list[str] = []
        for sheet in workbook.worksheets:
            lines = [f"### Feuille : {sheet.title}"]
            for row_index, row in enumerate(sheet.iter_rows(values_only=True), start=1):
                if row_index > MAX_SHEET_ROWS:
                    lines.append(
                        f"[... lignes suivantes omises (limite {MAX_SHEET_ROWS}) ...]"
                    )
                    break
                cells = ["" if value is None else str(value) for value in row]
                if any(cell.strip() for cell in cells):
                    lines.append("\t".join(cells))
            chunks.append("\n".join(lines))
        text = "\n\n".join(chunks).strip()
        sheet_count = len(workbook.worksheets)
    finally:
        workbook.close()

    if not text:
        raise FileLoadError("Classeur Excel vide.")
    return text, "Excel", f"{sheet_count} feuille(s)"


def _read_docx(path: Path) -> tuple[str, str, str]:
    try:
        import docx
    except ImportError as exc:
        raise FileLoadError(
            "Lecture Word indisponible : installez la dépendance « python-docx » "
            "(pip install python-docx) puis relancez l'application."
        ) from exc

    try:
        document = docx.Document(str(path))
        paragraphs = [paragraph.text for paragraph in document.paragraphs]
        for table in document.tables:
            for row in table.rows:
                paragraphs.append("\t".join(cell.text.strip() for cell in row.cells))
        text = "\n".join(part for part in paragraphs if part.strip()).strip()
    except Exception as exc:  # noqa: BLE001
        raise FileLoadError(f"Document Word illisible : {exc}") from exc

    if not text:
        raise FileLoadError("Document Word vide ou sans texte extractible.")
    return text, "Word", ""


def read_file(path: Path | str, max_chars: int = 12_000) -> LoadedFile:
    """Lit un fichier et retourne son contenu prêt pour le contexte du modèle."""

    file_path = Path(path).expanduser()
    if not file_path.exists():
        raise FileLoadError("Fichier introuvable.")
    if not file_path.is_file():
        raise FileLoadError("Ce chemin ne correspond pas à un fichier.")

    extension = file_path.suffix.lower()
    if extension not in SUPPORTED_EXTENSIONS:
        supported = ", ".join(sorted(SUPPORTED_EXTENSIONS))
        raise FileLoadError(
            f"Extension « {extension or 'sans extension'} » non prise en charge.\n"
            f"Formats acceptés : {supported}"
        )

    try:
        size = file_path.stat().st_size
    except OSError as exc:
        raise FileLoadError(f"Impossible de lire les métadonnées du fichier : {exc}") from exc
    if size > MAX_FILE_BYTES:
        raise FileLoadError(
            f"Fichier trop volumineux ({human_size(size)}), "
            f"limite fixée à {human_size(MAX_FILE_BYTES)}."
        )
    if size == 0:
        raise FileLoadError("Fichier vide.")

    try:
        if extension == ".pdf":
            text, kind, note = _read_pdf(file_path)
        elif extension in {".xlsx", ".xlsm"}:
            text, kind, note = _read_xlsx(file_path)
        elif extension == ".docx":
            text, kind, note = _read_docx(file_path)
        else:
            text, kind, note = _read_textual(file_path, extension)
    except FileLoadError:
        raise
    except Exception as exc:  # noqa: BLE001
        raise FileLoadError(f"Lecture impossible : {exc}") from exc

    text = text.replace("\x00", "")
    if not text.strip():
        raise FileLoadError("Fichier vide ou sans contenu texte exploitable.")

    text, truncated = truncate_middle(text, max(1, int(max_chars)))
    return LoadedFile(
        path=file_path.resolve(),
        name=file_path.name,
        size=size,
        kind=kind,
        text=text,
        truncated=truncated,
        note=note,
    )


def format_files_for_prompt(files: Sequence[LoadedFile], budget: int) -> str:
    """Construit un bloc de contexte borné pour une ou plusieurs pièces jointes."""

    if not files:
        return ""

    parts = [
        "Fichiers joints par l'utilisateur. Analyse leur contenu localement "
        "et appuie-toi dessus pour répondre :"
    ]
    remaining = max(0, int(budget))
    for item in files:
        header = (
            f"\n===== FICHIER : {item.name} "
            f"({item.kind}, {item.display_size}"
            + (f", {item.note}" if item.note else "")
            + ") ====="
        )
        header_size = len(header) + 1
        if remaining <= header_size + 40:
            parts.append(header + "\n[Contenu omis : budget de contexte épuisé]")
            remaining = 0
            continue
        available = remaining - header_size
        content = item.text
        if len(content) > available:
            content = (
                content[:available]
                + "\n[... contenu tronqué : budget de contexte épuisé ...]"
            )
        parts.append(header + "\n" + content)
        remaining -= header_size + len(content)
    return "\n".join(parts)
