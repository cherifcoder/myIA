"""Configuration persistante de myIA.

Le fichier de configuration est stocké dans ``%APPDATA%\\myIA\\config.json``
(ou ``~/.myia/config.json`` en secours) afin de rester accessible même quand
l'application est empaquetée en ``.exe`` avec PyInstaller.
"""

from __future__ import annotations

import json
import os
from dataclasses import asdict, dataclass, fields
from pathlib import Path

APP_NAME = "myIA"
DEFAULT_HOST = "http://127.0.0.1:11434"
DEFAULT_MODEL = "qwen2.5:7b"
DEFAULT_THEME = "light"
DEFAULT_STARTUP_POLICY = "ask"
THEMES = ("light", "dark")
STARTUP_POLICIES = ("ask", "use", "restart")

DEFAULT_SYSTEM_PROMPT = (
    "Tu es myIA, un assistant technique local qui fonctionne entièrement hors ligne. "
    "Réponds en français, de façon claire, structurée et concise. "
    "Lorsque des fichiers joints sont fournis dans le contexte, appuie-toi "
    "uniquement sur leur contenu, cite les passages utiles et signale les "
    "informations manquantes. Si une réponse ne peut pas être déduite des "
    "fichiers ou de la conversation, dis-le explicitement au lieu d'inventer. "
    "Pour le code, fournis des blocs complets et signale les hypothèses."
)


def app_data_dir() -> Path:
    """Retourne le dossier de données utilisateur de l'application."""

    base = os.environ.get("APPDATA") or os.environ.get("XDG_CONFIG_HOME")
    if base:
        path = Path(base) / APP_NAME
    else:
        path = Path.home() / f".{APP_NAME.lower()}"
    try:
        path.mkdir(parents=True, exist_ok=True)
    except OSError:
        path = Path.home() / f".{APP_NAME.lower()}"
        path.mkdir(parents=True, exist_ok=True)
    return path


CONFIG_PATH = app_data_dir() / "config.json"


@dataclass
class Settings:
    """Paramètres modifiables via ``config.json``."""

    model: str = DEFAULT_MODEL
    host: str = DEFAULT_HOST
    system_prompt: str = DEFAULT_SYSTEM_PROMPT
    temperature: float = 0.7
    num_ctx: int = 8192
    max_file_chars: int = 12_000
    max_total_context_chars: int = 16_000
    max_history_messages: int = 16
    max_history_chars: int = 8_000
    theme: str = DEFAULT_THEME
    startup_policy: str = DEFAULT_STARTUP_POLICY

    @classmethod
    def load(cls, path: Path | str | None = None) -> "Settings":
        """Charge la configuration en ignorant proprement les valeurs invalides."""

        target = Path(path) if path is not None else CONFIG_PATH
        settings = cls()
        try:
            raw = json.loads(target.read_text(encoding="utf-8-sig"))
        except (OSError, ValueError):
            return settings
        if not isinstance(raw, dict):
            return settings

        for field in fields(cls):
            value = raw.get(field.name)
            if value is None:
                continue
            try:
                if field.name in {"temperature"}:
                    value = float(value)
                elif field.name in {
                    "num_ctx",
                    "max_file_chars",
                    "max_total_context_chars",
                    "max_history_messages",
                    "max_history_chars",
                }:
                    value = int(value)
                else:
                    value = str(value)
            except (TypeError, ValueError):
                continue
            setattr(settings, field.name, value)

        settings.temperature = min(max(settings.temperature, 0.0), 2.0)
        settings.num_ctx = min(max(settings.num_ctx, 2_048), 131_072)
        settings.max_file_chars = min(max(settings.max_file_chars, 1_000), 200_000)
        settings.max_total_context_chars = min(
            max(settings.max_total_context_chars, 1_000), 400_000
        )
        settings.max_history_messages = min(max(settings.max_history_messages, 2), 200)
        settings.max_history_chars = min(max(settings.max_history_chars, 1_000), 200_000)
        if not settings.model.strip():
            settings.model = DEFAULT_MODEL
        if not settings.host.strip():
            settings.host = DEFAULT_HOST
        settings.host = settings.host.rstrip("/")
        if settings.theme not in THEMES:
            settings.theme = DEFAULT_THEME
        if settings.startup_policy not in STARTUP_POLICIES:
            settings.startup_policy = DEFAULT_STARTUP_POLICY
        return settings

    def save(self, path: Path | str | None = None) -> None:
        """Écrit la configuration de façon atomique (best effort)."""

        target = Path(path) if path is not None else CONFIG_PATH
        try:
            target.parent.mkdir(parents=True, exist_ok=True)
            temporary = target.with_suffix(target.suffix + ".tmp")
            temporary.write_text(
                json.dumps(asdict(self), ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
            os.replace(temporary, target)
        except OSError:
            # Une configuration non enregistrée ne doit jamais empêcher l'app de tourner.
            pass
