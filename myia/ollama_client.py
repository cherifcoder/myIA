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
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable, Iterator, Sequence
from urllib.parse import urlparse

import requests

from .config import DEFAULT_HOST, app_data_dir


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


def host_port(host: str) -> int:
    """Retourne le port TCP de l'URL Ollama (11434 par défaut)."""

    try:
        parsed = urlparse(_base(host))
        return int(parsed.port or 11434)
    except (ValueError, TypeError):
        return 11434


def parse_netstat_listeners(text: str, port: int) -> list[int]:
    """Extrait les PID à l'écoute sur ``port`` depuis une sortie ``netstat``.

    La fonction ne dépend pas de la langue de Windows : elle ne filtre pas sur
    le libellé de l'état (« LISTENING ») mais sur l'adresse locale et
    l'adresse distante nulle.
    """

    pids: set[int] = set()
    for line in str(text or "").splitlines():
        parts = line.split()
        if len(parts) < 5 or parts[0].upper() not in {"TCP", "TCPV6"}:
            continue
        local, foreign, pid_text = parts[1], parts[2], parts[4]
        if not local.rsplit(":", 1)[-1] == str(port):
            continue
        if not foreign.endswith(":0"):
            continue
        try:
            pid = int(pid_text)
        except ValueError:
            continue
        if pid > 0:
            pids.add(pid)
    return sorted(pids)


def _run_hidden(command: Sequence[str], timeout: float = 10.0) -> subprocess.CompletedProcess:
    creationflags = 0
    if sys.platform == "win32":
        creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    return subprocess.run(
        list(command),
        capture_output=True,
        text=True,
        errors="ignore",
        timeout=timeout,
        creationflags=creationflags,
    )


def find_server_pids(host: str) -> list[int]:
    """Retourne les PID du processus Ollama qui écoute sur le port local."""

    if sys.platform != "win32" or not is_local_host(host):
        return []
    port = host_port(host)
    pids: set[int] = set()
    for protocol in ("tcp", "tcpv6"):
        try:
            result = _run_hidden(["netstat", "-ano", "-p", protocol])
        except (OSError, subprocess.SubprocessError):
            continue
        pids.update(parse_netstat_listeners(result.stdout or "", port))
    return sorted(pids)


def _process_info(pid: int) -> tuple[bool, str]:
    """Indique si ``pid`` est bien un processus Ollama et retourne son nom."""

    try:
        result = _run_hidden(
            ["tasklist", "/FI", f"PID eq {int(pid)}", "/FO", "CSV", "/NH"], timeout=8.0
        )
    except (OSError, subprocess.SubprocessError):
        return False, ""
    output = (result.stdout or "").strip()
    lowered = output.lower()
    if "ollama" in lowered:
        first_line = output.splitlines()[0] if output else ""
        name = first_line.split(",")[0].strip().strip('"') or "ollama"
        return True, name
    return False, output


def stop_local_server(
    host: str,
    on_status: Callable[[str], None] | None = None,
    timeout: float = 20.0,
) -> list[int]:
    """Arrête l'instance Ollama locale qui écoute sur ``host``.

    Retourne les PID arrêtés. Refuse d'arrêter un processus qui n'est pas
    clairement identifié comme Ollama, afin de ne pas tuer un autre service.
    """

    if not is_local_host(host):
        raise OllamaError(
            "L'arrêt/relance automatique n'est pris en charge que pour une "
            "instance locale d'Ollama (127.0.0.1 / localhost)."
        )
    if not is_server_up(host):
        return []

    pids = find_server_pids(host)
    if not pids:
        raise OllamaError(
            "Le serveur Ollama répond mais son processus est introuvable sur "
            f"le port {host_port(host)}.\n"
            "Arrêtez-le manuellement (icône Ollama dans la barre des tâches), "
            "puis relancez myIA."
        )

    others: list[str] = []
    ollama_pids: list[int] = []
    for pid in pids:
        recognized, detail = _process_info(pid)
        if recognized:
            ollama_pids.append(pid)
        else:
            others.append(f"PID {pid} ({detail.splitlines()[0] if detail else 'inconnu'})")

    if others:
        raise OllamaError(
            f"Le port {host_port(host)} est utilisé par un programme qui ne "
            "semble pas être Ollama :\n  "
            + "\n  ".join(others)
            + "\n\nFermez ce programme ou changez le port dans la configuration."
        )

    if on_status:
        on_status("Arrêt de l'instance Ollama (PID " + ", ".join(map(str, ollama_pids)) + ")…")

    for pid in ollama_pids:
        try:
            _run_hidden(["taskkill", "/F", "/T", "/PID", str(pid)], timeout=15.0)
        except (OSError, subprocess.SubprocessError) as exc:
            raise OllamaError(f"Impossible d'arrêter le processus Ollama {pid} : {exc}") from exc

    deadline = time.monotonic() + max(2.0, timeout)
    while time.monotonic() < deadline:
        if not is_server_up(host, timeout=0.8):
            if on_status:
                on_status("Instance Ollama arrêtée.")
            return ollama_pids
        time.sleep(0.4)

    raise OllamaError(
        "L'instance Ollama est toujours active après la tentative d'arrêt.\n"
        "Quittez Ollama depuis la barre des tâches, puis cliquez de nouveau "
        "sur « Démarrer Qwen / Ollama »."
    )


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


def manifest_model_name(relative_path: str) -> str | None:
    """Déduit ``nom:tag`` depuis un chemin de manifeste Ollama.

    Exemple : ``registry.ollama.ai/library/qwen3.8/27b`` → ``qwen3.8:27b``.
    """

    parts = [part for part in str(relative_path or "").replace("\\", "/").split("/") if part]
    if len(parts) < 2:
        return None
    if any(part.startswith(".") for part in parts):
        return None
    if len(parts) >= 3 and (
        "." in parts[0] or ":" in parts[0] or parts[0] == "registry.ollama.ai"
    ):
        parts = parts[1:]
    if parts and parts[0] == "library":
        parts = parts[1:]
    if len(parts) < 2:
        return None
    name = "/".join(parts[:-1]).strip()
    tag = parts[-1].strip()
    if not name or not tag:
        return None
    return f"{name}:{tag}"


def _models_roots() -> list[Path]:
    roots: list[Path] = []
    configured = os.environ.get("OLLAMA_MODELS")
    if configured:
        roots.append(Path(configured).expanduser())
    home = Path.home()
    roots.append(home / ".ollama" / "models")
    user_profile = os.environ.get("USERPROFILE")
    if user_profile:
        roots.append(Path(user_profile) / ".ollama" / "models")
    unique: list[Path] = []
    seen: set[str] = set()
    for root in roots:
        key = str(root).lower()
        if key not in seen:
            seen.add(key)
            unique.append(root)
    return unique


def discover_local_models() -> list[ModelInfo]:
    """Liste les modèles téléchargés en lisant les manifestes Ollama.

    Cette détection fonctionne même quand le serveur Ollama est arrêté, ce qui
    permet de remplir la liste déroulante dès le démarrage de myIA.
    """

    found: dict[str, ModelInfo] = {}
    for root in _models_roots():
        manifests = root / "manifests"
        if not manifests.is_dir() and (root / "registry.ollama.ai").is_dir():
            manifests = root
        if not manifests.is_dir():
            continue
        try:
            paths = list(manifests.rglob("*"))
        except OSError:
            continue
        for path in paths:
            try:
                if not path.is_file():
                    continue
                relative = path.relative_to(manifests).as_posix()
            except (OSError, ValueError):
                continue
            name = manifest_model_name(relative)
            if not name or name in found:
                continue
            size = 0
            try:
                payload = json.loads(path.read_text(encoding="utf-8-sig"))
                if isinstance(payload, dict):
                    layers = payload.get("layers") or []
                    if isinstance(layers, list):
                        size = sum(
                            int(layer.get("size") or 0)
                            for layer in layers
                            if isinstance(layer, dict)
                        )
                    config = payload.get("config")
                    if isinstance(config, dict):
                        size += int(config.get("size") or 0)
            except (OSError, ValueError, TypeError):
                size = 0
            try:
                modified = datetime.fromtimestamp(
                    path.stat().st_mtime, tz=timezone.utc
                ).isoformat(timespec="seconds")
            except OSError:
                modified = ""
            found[name] = ModelInfo(name=name, size=max(0, size), modified_at=modified)
    return sorted(found.values(), key=lambda model: model.name.lower())


def detect_default_ollama(host: str) -> str | None:
    """Retourne l'URL Ollama par défaut si elle répond et remplace un port erroné.

    Cela évite d'attendre 60 s lorsqu'une ancienne configuration pointe vers un
    port local qui n'existe plus, alors que l'installation standard écoute sur
    127.0.0.1:11434.
    """

    configured = _base(host)
    default = _base(DEFAULT_HOST)
    if configured.lower() == default.lower():
        return None
    if not is_local_host(configured):
        return None
    if host_port(configured) == host_port(default):
        return None
    if is_server_up(default):
        return default
    return None


def _read_log_tail(path: Path | None, limit: int = 3000) -> str:
    if path is None:
        return ""
    try:
        text = path.read_text(encoding="utf-8", errors="replace").strip()
    except OSError:
        return ""
    if len(text) > limit:
        text = "…\n" + text[-limit:]
    return text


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

    # Le port est peut-être déjà occupé par une instance en cours de démarrage
    # (ou par un autre programme). Dans ce cas, lancer un second « ollama serve »
    # ne peut pas réussir : autant l'expliquer tout de suite.
    existing_pids = find_server_pids(host)
    if existing_pids:
        grace = time.monotonic() + 4.0
        while time.monotonic() < grace:
            if is_server_up(host, timeout=1.0):
                if on_status:
                    on_status("Serveur Ollama prêt.")
                return True
            time.sleep(0.3)
        recognized: list[str] = []
        others: list[str] = []
        for pid in existing_pids:
            is_ollama, detail = _process_info(pid)
            name = detail.splitlines()[0] if detail else "inconnu"
            line = f"PID {pid} ({name})"
            (recognized if is_ollama else others).append(line)
        port = host_port(host)
        if recognized:
            raise OllamaError(
                f"Une instance Ollama occupe déjà le port {port} mais son API ne "
                "répond pas.\n\nProcessus :\n  "
                + "\n  ".join(recognized)
                + "\n\nAttendez quelques secondes, ou arrêtez-la depuis la barre "
                "des tâches puis relancez myIA.\n"
                "L'option « Arrêter et relancer » du démarrage peut aussi être utilisée."
            )
        raise OllamaError(
            f"Le port {port} est déjà utilisé par un autre programme :\n  "
            + "\n  ".join(others)
            + "\n\nLibérez ce port ou modifiez « host » dans la configuration "
            "(http://127.0.0.1:11434 par défaut)."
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

    log_path: Path | None = app_data_dir() / "ollama-serve.log"
    log_handle = None
    try:
        log_handle = log_path.open("w", encoding="utf-8", errors="replace")
    except OSError:
        log_path = None

    try:
        process = subprocess.Popen(
            [executable, "serve"],
            stdin=subprocess.DEVNULL,
            stdout=log_handle if log_handle is not None else subprocess.DEVNULL,
            stderr=subprocess.STDOUT if log_handle is not None else subprocess.DEVNULL,
            creationflags=creationflags,
            close_fds=True,
        )
    except OSError as exc:
        raise OllamaError(
            f"Impossible de lancer « ollama serve » :\n{exc}\n\n"
            "Essayez de lancer « ollama serve » dans un terminal pour voir le détail."
        ) from exc
    finally:
        if log_handle is not None:
            log_handle.close()

    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if stop_event is not None and stop_event.is_set():
            raise OllamaError("Démarrage annulé.")
        if is_server_up(host, timeout=1.0):
            if on_status:
                on_status("Serveur Ollama prêt.")
            return True
        exit_code = process.poll()
        if exit_code is not None:
            # Laisse une dernière chance à une instance détachée de répondre.
            for _ in range(8):
                if is_server_up(host, timeout=0.8):
                    if on_status:
                        on_status("Serveur Ollama prêt.")
                    return True
                time.sleep(0.25)
            tail = _read_log_tail(log_path)
            detail = f"\n\nJournal ({log_path}) :\n{tail}" if tail else ""
            raise OllamaError(
                f"« ollama serve » s'est arrêté (code {exit_code}) sans rendre "
                f"l'API disponible sur {_base(host)}.{detail}"
            )
        time.sleep(0.5)

    tail = _read_log_tail(log_path)
    detail = f"\n\nJournal ({log_path}) :\n{tail}" if tail else ""
    raise OllamaError(
        f"Le serveur Ollama n'a pas répondu dans le délai imparti ({int(timeout)} s) "
        f"sur {_base(host)}.{detail}\n\n"
        "Vérifiez qu'aucune autre instance n'est bloquée, puis lancez "
        "« ollama serve » dans un terminal pour lire le message d'erreur exact."
    )


def restart_server(
    host: str,
    on_status: Callable[[str], None] | None = None,
    stop_event=None,
    timeout: float = 60.0,
) -> bool:
    """Arrête puis relance l'instance Ollama locale."""

    stop_local_server(host, on_status=on_status)
    # Laisse à l'éventuelle application de barre des tâches Ollama le temps de
    # relancer elle-même le serveur, pour éviter deux ``ollama serve`` en course.
    time.sleep(0.8)
    if is_server_up(host):
        if on_status:
            on_status("Serveur Ollama relancé.")
        return True
    if on_status:
        on_status("Redémarrage du serveur Ollama…")
    return ensure_server(host, on_status=on_status, stop_event=stop_event, timeout=timeout)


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
