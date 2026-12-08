"""Persistance locale de l'historique des conversations.

Chaque conversation est enregistrée dans un fichier JSON indépendant sous
``%APPDATA%\\myIA\\conversations``. Les écritures sont atomiques : un problème
disque ne doit jamais corrompre une conversation existante.
"""

from __future__ import annotations

import json
import os
import re
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .config import app_data_dir

HISTORY_DIR_NAME = "conversations"
SCHEMA_VERSION = 1
TITLE_LIMIT = 64
_SAFE_ID = re.compile(r"^[A-Za-z0-9_-]{8,64}$")


class HistoryError(RuntimeError):
    """Erreur de lecture/écriture de l'historique, affichable telle quelle."""


def iso_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def parse_iso(value: str) -> datetime | None:
    try:
        parsed = datetime.fromisoformat(str(value))
    except (TypeError, ValueError):
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed


def format_local(value: str) -> str:
    """Formate une date ISO en heure locale lisible."""

    parsed = parse_iso(value)
    if parsed is None:
        return str(value or "")
    return parsed.astimezone().strftime("%d/%m/%Y %H:%M")


def title_from_text(text: str, limit: int = TITLE_LIMIT) -> str:
    """Construit un titre court à partir du premier message."""

    one_line = " ".join(str(text or "").split())
    if not one_line:
        return "Nouvelle conversation"
    if len(one_line) <= limit:
        return one_line
    return one_line[: max(1, limit - 1)].rstrip() + "…"


def _safe_text(value: Any, limit: int | None = None) -> str:
    text = value if isinstance(value, str) else ""
    if limit is not None:
        return text[:limit]
    return text


@dataclass
class Conversation:
    """Une conversation complète, prête à être sauvegardée."""

    id: str
    title: str
    created_at: str
    updated_at: str
    model: str
    messages: list[dict[str, Any]] = field(default_factory=list)
    files: list[dict[str, Any]] = field(default_factory=list)

    @classmethod
    def new(cls, model: str) -> "Conversation":
        now = iso_now()
        return cls(
            id=uuid.uuid4().hex,
            title="Nouvelle conversation",
            created_at=now,
            updated_at=now,
            model=model or "",
        )

    @property
    def message_count(self) -> int:
        return sum(
            1
            for message in self.messages
            if message.get("role") in {"user", "assistant"} and message.get("content")
        )

    @property
    def first_time(self) -> str:
        """Heure du premier message (pour l'affichage)."""

        for message in self.messages:
            stamp = message.get("time")
            if isinstance(stamp, str) and stamp:
                return stamp
        return ""

    def touch(self) -> None:
        self.updated_at = iso_now()

    def to_dict(self) -> dict[str, Any]:
        return {
            "version": SCHEMA_VERSION,
            "id": self.id,
            "title": self.title,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
            "model": self.model,
            "messages": self.messages,
            "files": self.files,
        }

    @classmethod
    def from_dict(cls, raw: Any) -> "Conversation":
        if not isinstance(raw, dict):
            raise ValueError("Conversation invalide.")

        conversation_id = _safe_text(raw.get("id"))
        if not _SAFE_ID.match(conversation_id):
            raise ValueError("Identifiant de conversation invalide.")

        created_at = _safe_text(raw.get("created_at")) or iso_now()
        updated_at = _safe_text(raw.get("updated_at")) or created_at
        title = _safe_text(raw.get("title"), TITLE_LIMIT * 2).strip()
        model = _safe_text(raw.get("model"), 200).strip()

        messages: list[dict[str, Any]] = []
        raw_messages = raw.get("messages")
        if isinstance(raw_messages, list):
            for item in raw_messages:
                if not isinstance(item, dict):
                    continue
                role = item.get("role")
                content = item.get("content")
                if role not in {"user", "assistant"} or not isinstance(content, str):
                    continue
                entry: dict[str, Any] = {"role": role, "content": content}
                stamp = item.get("time")
                if isinstance(stamp, str) and stamp:
                    entry["time"] = stamp
                elapsed = item.get("elapsed")
                try:
                    if elapsed is not None:
                        entry["elapsed"] = max(0.0, float(elapsed))
                except (TypeError, ValueError):
                    pass
                messages.append(entry)

        files: list[dict[str, Any]] = []
        raw_files = raw.get("files")
        if isinstance(raw_files, list):
            for item in raw_files:
                if not isinstance(item, dict):
                    continue
                text = item.get("text")
                if not isinstance(text, str):
                    continue
                try:
                    size = max(0, int(item.get("size") or 0))
                except (TypeError, ValueError):
                    size = 0
                files.append(
                    {
                        "path": _safe_text(item.get("path"), 4096),
                        "name": _safe_text(item.get("name"), 512) or "fichier",
                        "size": size,
                        "kind": _safe_text(item.get("kind"), 32),
                        "text": text,
                        "truncated": bool(item.get("truncated")),
                        "note": _safe_text(item.get("note"), 512),
                    }
                )

        return cls(
            id=conversation_id,
            title=title or "Nouvelle conversation",
            created_at=created_at,
            updated_at=updated_at,
            model=model,
            messages=messages,
            files=files,
        )


class ConversationStore:
    """Gère les fichiers de conversation dans un dossier local."""

    def __init__(self, directory: Path | str | None = None) -> None:
        self.directory = Path(directory) if directory is not None else app_data_dir() / HISTORY_DIR_NAME
        try:
            self.directory.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            raise HistoryError(
                f"Impossible de créer le dossier d'historique :\n{self.directory}\n{exc}"
            ) from exc

    def _path(self, conversation_id: str) -> Path:
        if not _SAFE_ID.match(str(conversation_id)):
            raise HistoryError("Identifiant de conversation invalide.")
        return self.directory / f"{conversation_id}.json"

    def save(self, conversation: Conversation) -> None:
        target = self._path(conversation.id)
        try:
            self.directory.mkdir(parents=True, exist_ok=True)
            temporary = target.with_suffix(".json.tmp")
            temporary.write_text(
                json.dumps(conversation.to_dict(), ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
            os.replace(temporary, target)
        except OSError as exc:
            raise HistoryError(f"Impossible d'enregistrer la conversation : {exc}") from exc

    def load(self, conversation_id: str) -> Conversation:
        target = self._path(conversation_id)
        try:
            raw = json.loads(target.read_text(encoding="utf-8-sig"))
        except FileNotFoundError as exc:
            raise HistoryError("Cette conversation n'existe plus.") from exc
        except (OSError, ValueError) as exc:
            raise HistoryError(f"Conversation illisible : {exc}") from exc
        try:
            return Conversation.from_dict(raw)
        except ValueError as exc:
            raise HistoryError(f"Conversation invalide : {exc}") from exc

    def list(self) -> list[Conversation]:
        items: list[Conversation] = []
        try:
            paths = list(self.directory.glob("*.json"))
        except OSError:
            return items
        for path in paths:
            try:
                raw = json.loads(path.read_text(encoding="utf-8-sig"))
                items.append(Conversation.from_dict(raw))
            except (OSError, ValueError):
                # Un fichier corrompu ne doit pas cacher les autres conversations.
                continue
        items.sort(key=lambda item: item.updated_at, reverse=True)
        return items

    def delete(self, conversation_id: str) -> None:
        target = self._path(conversation_id)
        try:
            target.unlink(missing_ok=True)
        except OSError as exc:
            raise HistoryError(f"Impossible de supprimer la conversation : {exc}") from exc
