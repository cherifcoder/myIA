"""Analyse statistique locale de fichiers tabulaires.

Le module utilise **pandas** et **NumPy** pour les calculs vectorisés, mais
leurs imports sont différés afin que myIA puisse démarrer même si les roues
n'ont pas encore été installées. Les données restent sur la machine : aucun
contenu n'est envoyé à Ollama ni à un service distant.

Formats pris en charge : CSV, TSV, XLSX et XLSM. L'analyse décrit les lignes,
les colonnes, les valeurs manquantes, les statistiques numériques et les
modalités principales des colonnes catégorielles.
"""

from __future__ import annotations

import csv
import math
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Sequence

TABULAR_EXTENSIONS = {".csv", ".tsv", ".xlsx", ".xlsm"}
MAX_DETAIL_COLUMNS = 48
MAX_CORRELATION_COLUMNS = 30
MAX_CORRELATIONS = 8
MAX_TOP_VALUES = 3
MAX_SHEETS = 20


class StatsError(RuntimeError):
    """Erreur d'analyse destinée à être affichée à l'utilisateur."""


@dataclass(frozen=True)
class StatsReport:
    """Résumé textuel prêt à être copié ou inséré dans un message."""

    text: str
    file_count: int
    sheet_count: int


def _load_libraries() -> tuple[Any, Any]:
    """Importe pandas et NumPy au moment de l'analyse seulement."""

    try:
        import numpy as np  # type: ignore[import-not-found]
        import pandas as pd  # type: ignore[import-not-found]
    except ImportError as exc:  # pragma: no cover - dépend de l'environnement
        raise StatsError(
            "Analyse statistique indisponible : installez « pandas » et « numpy » "
            "avec :\n\npython -m pip install pandas numpy\n\n"
            "puis relancez myIA."
        ) from exc
    return pd, np


def _format_int(value: Any) -> str:
    try:
        number = int(value)
    except (TypeError, ValueError, OverflowError):
        return "0"
    return f"{number:,}".replace(",", " ")


def _format_number(value: Any) -> str:
    """Format court et lisible, avec la virgule décimale française."""

    try:
        number = float(value)
    except (TypeError, ValueError, OverflowError):
        return "n/a"
    if not math.isfinite(number):
        return "n/a"
    if number == 0:
        return "0"
    magnitude = abs(number)
    if magnitude >= 1_000_000 or magnitude < 0.001:
        return f"{number:.3e}".replace(".", ",")
    if magnitude >= 1_000:
        return f"{number:,.2f}".replace(",", " ").replace(".", ",")
    text = f"{number:.4f}".rstrip("0").rstrip(".")
    return text.replace(".", ",") if text else "0"


def _format_percent(part: int, total: int) -> str:
    if total <= 0:
        return "0 %"
    return f"{part * 100 / total:.1f} %".replace(".", ",")


def _short_value(value: Any, limit: int = 60) -> str:
    text = " ".join(str(value).split())
    if len(text) > limit:
        text = text[: limit - 1].rstrip() + "…"
    return text or "(vide)"


def _unique_columns(columns: Sequence[Any], pd: Any) -> list[str]:
    """Rend les noms de colonnes uniques et non vides pour les tableaux."""

    names: list[str] = []
    used: dict[str, int] = {}
    for index, raw in enumerate(columns):
        name = str(raw).strip() or f"colonne_{index + 1}"
        count = used.get(name, 0)
        used[name] = count + 1
        if count:
            name = f"{name}_{count + 1}"
        names.append(name)
    return names


def _normalise_frame(frame: Any, pd: Any) -> Any:
    """Nettoie les lignes/colonnes vides et les cellules numériques textuelles."""

    cleaned = frame.dropna(how="all").dropna(axis=1, how="all").copy()
    cleaned.columns = _unique_columns(list(cleaned.columns), pd)

    # Les CSV français utilisent souvent « 1 234,56 » dans des colonnes texte.
    # On convertit uniquement une colonne dont au moins 80 % des valeurs non
    # vides sont numériques, et on protège les identifiants à zéro initial.
    for column in cleaned.columns:
        series = cleaned[column]
        if not (pd.api.types.is_object_dtype(series) or pd.api.types.is_string_dtype(series)):
            continue
        values = series.dropna().astype(str).str.strip()
        if values.empty:
            continue
        if values.str.match(r"^0\d+").any():
            continue
        prepared = (
            values.str.replace("\u202f", "", regex=False)
            .str.replace(" ", "", regex=False)
            .str.replace(",", ".", regex=False)
        )
        converted = pd.to_numeric(prepared, errors="coerce")
        if converted.notna().mean() >= 0.8:
            full = (
                series.astype("string")
                .str.replace("\u202f", "", regex=False)
                .str.replace(" ", "", regex=False)
                .str.replace(",", ".", regex=False)
            )
            cleaned[column] = pd.to_numeric(full, errors="coerce")
    return cleaned


def _sniff_delimiter(sample: str) -> str:
    try:
        dialect = csv.Sniffer().sniff(sample, delimiters=",;\t|")
        return dialect.delimiter
    except csv.Error:
        return ","


def _read_csv(path: Path, pd: Any) -> Any:
    """Lit un CSV/TSV en essayant les encodages usuels de Windows."""

    last_error: Exception | None = None
    for encoding in ("utf-8-sig", "cp1252", "latin-1"):
        try:
            if path.suffix.lower() == ".tsv":
                separator = "\t"
            else:
                sample = path.read_text(encoding=encoding, errors="replace")[:65536]
                separator = _sniff_delimiter(sample)
            return pd.read_csv(
                path,
                sep=separator,
                encoding=encoding,
                engine="python",
                on_bad_lines="skip",
                skipinitialspace=True,
            )
        except (UnicodeDecodeError, pd.errors.ParserError, pd.errors.EmptyDataError) as exc:
            last_error = exc
            continue
    raise StatsError(f"CSV/TSV illisible : {last_error or 'format non reconnu'}")


def _summarise_frame(
    frame: Any,
    source: str,
    sheet_name: str | None,
    pd: Any,
    np: Any,
) -> str:
    frame = _normalise_frame(frame, pd)
    rows = int(len(frame))
    columns = int(len(frame.columns))
    missing = int(frame.isna().sum().sum()) if columns else 0
    total_cells = rows * columns

    title = f"===== {source} ====="
    if sheet_name is not None:
        title = f"===== {source} · feuille « {sheet_name} » ====="
    lines = [
        title,
        f"Lignes : {_format_int(rows)} · Colonnes : {_format_int(columns)} · "
        f"Valeurs manquantes : {_format_int(missing)} "
        f"({_format_percent(missing, total_cells)})",
    ]
    if columns:
        lines.append("Colonnes : " + ", ".join(str(name) for name in frame.columns[:40]))
        if columns > 40:
            lines[-1] += f", … (+{columns - 40})"
    if rows == 0 or columns == 0:
        lines.append("Tableau vide : aucune statistique descriptive à calculer.")
        return "\n".join(lines)

    numeric = frame.select_dtypes(include=[np.number])
    if len(numeric.columns):
        lines.append("")
        lines.append(f"Colonnes numériques ({_format_int(len(numeric.columns))}) :")
        description = numeric.describe(percentiles=[0.25, 0.5, 0.75]).T
        for index, (name, row) in enumerate(description.iterrows()):
            if index >= MAX_DETAIL_COLUMNS:
                lines.append(
                    f"… {_format_int(len(numeric.columns) - MAX_DETAIL_COLUMNS)} "
                    "colonne(s) numérique(s) supplémentaire(s) non détaillée(s)."
                )
                break
            column_missing = int(numeric[name].isna().sum())
            lines.append(
                f"- {name} : n={_format_int(row.get('count', 0))}, "
                f"manquantes={_format_int(column_missing)}, "
                f"moyenne={_format_number(row.get('mean'))}, "
                f"médiane={_format_number(row.get('50%'))}, "
                f"écart-type={_format_number(row.get('std'))}"
            )
            lines.append(
                f"  min={_format_number(row.get('min'))}, "
                f"Q1={_format_number(row.get('25%'))}, "
                f"Q3={_format_number(row.get('75%'))}, "
                f"max={_format_number(row.get('max'))}"
            )

    categorical = [name for name in frame.columns if name not in numeric.columns]
    if categorical:
        lines.append("")
        lines.append(f"Colonnes texte / catégorielles ({_format_int(len(categorical))}) :")
        for index, name in enumerate(categorical):
            if index >= MAX_DETAIL_COLUMNS:
                lines.append(
                    f"… {_format_int(len(categorical) - MAX_DETAIL_COLUMNS)} "
                    "colonne(s) catégorielle(s) supplémentaire(s) non détaillée(s)."
                )
                break
            series = frame[name]
            non_null = int(series.notna().sum())
            column_missing = int(series.isna().sum())
            unique = int(series.nunique(dropna=True))
            counts = series.astype("string").value_counts(dropna=True).head(MAX_TOP_VALUES)
            if counts.empty:
                top = "aucune valeur"
            else:
                top = " · ".join(
                    f"{_short_value(value)!r} ({_format_int(count)})"
                    for value, count in counts.items()
                )
            lines.append(
                f"- {name} : n={_format_int(non_null)}, "
                f"manquantes={_format_int(column_missing)}, "
                f"uniques={_format_int(unique)}, principales={top}"
            )

    if len(numeric.columns) >= 2:
        correlation_frame = numeric.iloc[:, :MAX_CORRELATION_COLUMNS]
        correlations = correlation_frame.corr(numeric_only=True)
        pairs: list[tuple[float, float, str, str]] = []
        columns_list = list(correlations.columns)
        for left_index, left in enumerate(columns_list):
            for right in columns_list[left_index + 1 :]:
                value = correlations.loc[left, right]
                try:
                    numeric_value = float(value)
                except (TypeError, ValueError):
                    continue
                if math.isfinite(numeric_value) and abs(numeric_value) >= 0.5:
                    pairs.append((abs(numeric_value), numeric_value, str(left), str(right)))
        pairs.sort(reverse=True)
        if pairs:
            lines.append("")
            lines.append("Corrélations notables (Pearson, |r| ≥ 0,5) :")
            for _, value, left, right in pairs[:MAX_CORRELATIONS]:
                lines.append(f"- {left} / {right} : r={_format_number(value)}")
            if len(numeric.columns) > MAX_CORRELATION_COLUMNS:
                lines.append(
                    f"Analyse limitée aux {MAX_CORRELATION_COLUMNS} premières "
                    "colonnes numériques pour rester rapide."
                )

    return "\n".join(lines)


def analyze_tabular_files(paths: Sequence[str | Path]) -> StatsReport:
    """Calcule un rapport descriptif pour les fichiers tabulaires fournis."""

    pd, np = _load_libraries()
    candidates = [
        Path(path).expanduser()
        for path in paths
        if Path(path).suffix.lower() in TABULAR_EXTENSIONS
    ]
    if not candidates:
        raise StatsError(
            "Aucun fichier tabulaire joint. Ajoutez un fichier CSV, TSV, XLSX ou XLSM, "
            "puis relancez l'analyse."
        )

    sections = [
        f"Analyse statistique locale — pandas {pd.__version__} · NumPy {np.__version__}",
        "Calculs vectorisés effectués sur la machine, sans envoi de données.",
    ]
    analysed_files = 0
    analysed_sheets = 0

    for path in candidates:
        if not path.exists():
            sections.append(
                f"\n===== {path.name} =====\n"
                f"⚠ Fichier introuvable : {path}"
            )
            continue
        if not path.is_file():
            sections.append(f"\n===== {path.name} =====\n⚠ Ce chemin n'est pas un fichier.")
            continue

        try:
            if path.suffix.lower() in {".xlsx", ".xlsm"}:
                sheets = pd.read_excel(path, sheet_name=None, engine="openpyxl")
                items = list(sheets.items())
                if len(items) > MAX_SHEETS:
                    items = items[:MAX_SHEETS]
                    sections.append(
                        f"\n===== {path.name} =====\n"
                        f"Analyse limitée aux {MAX_SHEETS} premières feuilles."
                    )
            else:
                items = [(None, _read_csv(path, pd))]
        except StatsError as exc:
            sections.append(f"\n===== {path.name} =====\n⚠ {exc}")
            continue
        except ImportError as exc:
            sections.append(
                f"\n===== {path.name} =====\n"
                "⚠ Lecture Excel indisponible : installez « openpyxl » "
                f"(pip install openpyxl).\nDétail : {exc}"
            )
            continue
        except Exception as exc:  # noqa: BLE001 - un fichier ne doit pas bloquer les autres
            sections.append(f"\n===== {path.name} =====\n⚠ Lecture impossible : {exc}")
            continue

        analysed_files += 1
        if not items:
            sections.append(f"\n===== {path.name} =====\n⚠ Aucune feuille exploitable.")
            continue
        for sheet_name, frame in items:
            analysed_sheets += 1
            try:
                sections.append(
                    "\n" + _summarise_frame(frame, path.name, sheet_name, pd, np)
                )
            except Exception as exc:  # noqa: BLE001
                sections.append(
                    f"\n===== {path.name}"
                    + (f" · feuille « {sheet_name} »" if sheet_name else "")
                    + f" =====\n⚠ Analyse impossible : {exc}"
                )

    if analysed_files == 0:
        raise StatsError(
            "Aucun fichier n'a pu être analysé. Vérifiez les formats (CSV, TSV, XLSX, XLSM) "
            "et les messages d'erreur ci-dessous.\n\n" + "\n".join(sections[2:])
        )

    sections.append(
        "\nRappel : ces statistiques décrivent les données brutes ; elles ne remplacent "
        "pas une interprétation métier."
    )
    return StatsReport(
        text="\n".join(sections).strip(),
        file_count=analysed_files,
        sheet_count=analysed_sheets,
    )
