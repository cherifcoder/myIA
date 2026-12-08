"""Client minimal pour l'API locale d'Ollama.

Toutes les fonctions sont bloquantes : elles sont destinées à être appelées
depuis un thread de travail, jamais depuis le thread Tkinter.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import time
from dataclasses import dataclass
from typing import Callable, Iterator, Sequence

import requests

from .config import DEFAULT_HOST


class OllamaError(RuntimeError):
    """Erreur lisible par l'utilisateur (message directement affichable)."""


@dataclass(frozen=True)
class ModelInfo:
    name: str
    size: int = 0
    modified_at: str = ""

    @property
    def size_gb(self) -> float:
        return self.size / (1024 ** 3)


def _base(host: str) -> str:
    return (host or DEFAULT_HOST).strip().rstrip("/")


def is_local_host(host: str) -> bool:
    lowered = _base(host).lower()
    return any(
        marker in lowered
        for marker in ("127.0.0.1", "localhost", "::1", "0.0.0.0")
    )


def find_ollama_executable() -> str | None:
    """Localise ``ollama.exe`` (PATH puis emplacements d'installation usuels)."""

    found = shutil.which("ollama") or shutil.which("ollama.exe")
    if found:
        return found

    candidates: list[str] = []
    local_appdata = os.environ.get("LOCALAPPDATA")
    if local_appdata:
        candidates.append(os.path.join(local_appdata, "Programs", "Ollama", "ollama.exe"))
    program_files = os.environ.get("ProgramFiles")
    if program_files:
        candidates.append(os.path.join(program_files, "Ollama", "ollama.exe"))
    candidates.extend(
        [
            r"C:\Program Files\Ollama\ollama.exe",
            r"C:\Program Files (x86)\Ollama\ollama.exe",
        ]
    )
    for candidate in candidates:
        if os.path.isfile(candidate):
            return candidate
    return None


def is_server_up(host: str, timeout: float = 1.5) -> bool:
    """Vérifie que l'API Ollama répond sur ``/api/tags``."""

    try:
        response = requests.get(_base(host) + "/api/tags", timeout=timeout)
    except requests.RequestException:
        return False
    return response.status_code == 200


def list_models(host: str, timeout: float = 8.0) -> list[ModelInfo]:
    """Liste les modèles installés localement."""

    try:
        response = requests.get(_base(host) + "/api/tags", timeout=timeout)
        response.raise_for_status()
        payload = response.json()
    except requests.RequestException as exc:
        raise OllamaError(
            f"Serveur Ollama injoignable sur {_base(host)}.\n{exc}"
        ) from exc
    except ValueError as exc:
        raise OllamaError("Réponse invalide de l'API Ollama (/api/tags).") from exc

    models: list[ModelInfo] = []
    for item in payload.get("models", []) or []:
        if not isinstance(item, dict):
            continue
        name = str(item.get("name") or item.get("model") or "").strip()
        if not name:
            continue
        try:
            size = int(item.get("size") or 0)
        except (TypeError, ValueError):
            size = 0
        models.append(
            ModelInfo(
                name=name,
                size=size,
                modified_at=str(item.get("modified_at") or ""),
            )
        )
    models.sort(key=lambda model: model.name.lower())
    return models


def model_available(names: Sequence[str], requested: str) -> bool:
    """Indique si ``requested`` correspond exactement à un modèle installé."""

    requested = (requested or "").strip().lower()
    if not requested:
        return False
    available = {str(name).strip().lower() for name in names if str(name).strip()}
    candidates = {requested}
    if ":" not in requested:
        candidates.add(requested + ":latest")
    return bool(candidates & available)


def ensure_server(
    host: str,
    on_status: Callable[[str], None] | None = None,
    stop_event=None,
    timeout: float = 60.0,
) -> bool:
    """Démarre ``ollama serve`` si nécessaire et attend que l'API réponde."""

    if is_server_up(host):
        return True
    if not is_local_host(host):
        raise OllamaError(
            f"Le serveur distant {host} ne répond pas.\n"
            "Le démarrage automatique n'est possible que pour une instance locale."
        )

    executable = find_ollama_executable()
    if executable is None:
        raise OllamaError(
            "Ollama est introuvable sur cette machine.\n\n"
            "1. Installez Ollama depuis https://ollama.com/download\n"
            "2. Relancez myIA, puis cliquez de nouveau sur « Démarrer Qwen / Ollama »."
        )

    if on_status:
        on_status("Démarrage du serveur Ollama…")

    creationflags = 0
    if sys.platform == "win32":
        creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)

    try:
        subprocess.Popen(
            [executable, "serve"],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            creationflags=creationflags,
            close_fds=True,
        )
    except OSError as exc:
        raise OllamaError(
            f"Impossible de lancer « ollama serve » :\n{exc}\n\n"
            "Essayez de lancer « ollama serve » dans un terminal pour voir le détail."
        ) from exc

    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if stop_event is not None and stop_event.is_set():
            raise OllamaError("Démarrage annulé.")
        if is_server_up(host, timeout=1.0):
            if on_status:
                on_status("Serveur Ollama prêt.")
            return True
        time.sleep(0.5)

    raise OllamaError(
        "Le serveur Ollama n'a pas démarré dans le délai imparti (60 s).\n\n"
        "Vérifiez qu'aucune autre instance est bloquée, puis lancez "
        "« ollama serve » dans un terminal pour lire le message d'erreur exact."
    )


def _safe_text(response: requests.Response, limit: int = 600) -> str:
    try:
        return (response.text or "").strip()[:limit]
    except Exception:  # noqa: BLE001 - le corps d'erreur ne doit jamais masquer l'erreur initiale
        return ""


def stream_chat(
    host: str,
    model: str,
    messages: Sequence[dict[str, str]],
    options: dict | None = None,
    cancel_event=None,
    connect_timeout: float = 5.0,
    read_timeout: float = 600.0,
) -> Iterator[str]:
    """Génère une réponse en streaming et produit les fragments de texte.

    Lève :class:`OllamaError` avec un message utilisateur en cas de problème.
    """

    payload: dict = {
        "model": model,
        "messages": list(messages),
        "stream": True,
    }
    if options:
        payload["options"] = dict(options)

    url = _base(host) + "/api/chat"
    try:
        response = requests.post(
            url,
            json=payload,
            stream=True,
            timeout=(connect_timeout, read_timeout),
        )
    except requests.exceptions.Timeout as exc:
        raise OllamaError(
            "Délai de connexion dépassé avec Ollama (5 s).\n"
            "Vérifiez que le serveur est démarré et que le port 11434 est libre."
        ) from exc
    except requests.exceptions.ConnectionError as exc:
        raise OllamaError(
            "Connexion impossible au serveur Ollama sur "
            f"{_base(host)}.\nCliquez sur « Démarrer Qwen / Ollama ». "
            f"\n\nDétail : {exc}"
        ) from exc
    except requests.exceptions.RequestException as exc:
        raise OllamaError(f"Erreur réseau pendant l'appel à Ollama : {exc}") from exc

    try:
        if response.status_code == 404:
            detail = _safe_text(response)
            raise OllamaError(
                f"Le modèle « {model} » est introuvable sur ce serveur Ollama.\n\n"
                f"Téléchargez-le avec :\n    ollama pull {model}\n"
                "ou utilisez le bouton « Télécharger le modèle »."
                + (f"\n\nDétail : {detail}" if detail else "")
            )
        if response.status_code >= 400:
            detail = _safe_text(response)
            raise OllamaError(
                f"Ollama a renvoyé une erreur HTTP {response.status_code}."
                + (f"\n{detail}" if detail else "")
            )

        for raw_line in response.iter_lines():  # bytes : json.loads gère l'UTF-8
            if cancel_event is not None and cancel_event.is_set():
                break
            if not raw_line:
                continue
            try:
                event = json.loads(raw_line)
            except ValueError:
                continue
            if not isinstance(event, dict):
                continue
            if event.get("error"):
                raise OllamaError(str(event["error"]))
            message = event.get("message") or {}
            chunk = message.get("content") or ""
            if chunk:
                yield chunk
            if event.get("done"):
                break
    except requests.exceptions.ReadTimeout as exc:
        raise OllamaError(
            "Ollama n'a pas envoyé de réponse dans le délai imparti (600 s).\n"
            "Le modèle est peut-être trop volumineux pour la mémoire disponible."
        ) from exc
    except requests.exceptions.RequestException as exc:
        raise OllamaError(f"Connexion interrompue avec Ollama : {exc}") from exc
    finally:
        response.close()


def pull_model(
    host: str,
    name: str,
    on_progress: Callable[[str], None] | None = None,
    cancel_event=None,
) -> None:
    """Télécharge un modèle depuis le registre Ollama (streaming de progression)."""

    url = _base(host) + "/api/pull"
    try:
        response = requests.post(
            url,
            json={"name": name, "stream": True},
            stream=True,
            timeout=(5.0, 120.0),
        )
    except requests.exceptions.RequestException as exc:
        raise OllamaError(f"Impossible de démarrer le téléchargement : {exc}") from exc

    try:
        if response.status_code >= 400:
            detail = _safe_text(response)
            raise OllamaError(
                f"Téléchargement refusé (HTTP {response.status_code})."
                + (f"\n{detail}" if detail else "")
            )

        last_message = ""
        for raw_line in response.iter_lines():  # bytes : json.loads gère l'UTF-8
            if cancel_event is not None and cancel_event.is_set():
                raise OllamaError("Téléchargement annulé.")
            if not raw_line:
                continue
            try:
                event = json.loads(raw_line)
            except ValueError:
                continue
            if not isinstance(event, dict):
                continue
            if event.get("error"):
                raise OllamaError(str(event["error"]))

            status = str(event.get("status") or "").strip()
            total = event.get("total") or 0
            completed = event.get("completed") or 0
            try:
                total = int(total)
                completed = int(completed)
            except (TypeError, ValueError):
                total = 0
                completed = 0

            if status and total > 0:
                percent = max(0, min(100, int(completed * 100 / total)))
                message = f"{status} — {percent} %"
            else:
                message = status

            if message and message != last_message:
                last_message = message
                if on_progress:
                    on_progress(message)
            if status == "success":
                break
    except requests.exceptions.RequestException as exc:
        raise OllamaError(f"Téléchargement interrompu : {exc}") from exc
    finally:
        response.close()
