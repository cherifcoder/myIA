"""Interface graphique Tkinter de myIA.

Le thread Tkinter ne fait jamais d'appel réseau ou disque long : les workers
communiquent avec l'interface via une ``queue.Queue`` pollée par ``after()``.
"""

from __future__ import annotations

import queue
import re
import threading
import time
import tkinter as tk
import tkinter.font as tkfont
from pathlib import Path
from tkinter import filedialog, messagebox, ttk
from typing import Any, Sequence

from .config import Settings
from .file_loader import (
    SUPPORTED_EXTENSIONS,
    FileLoadError,
    LoadedFile,
    format_files_for_prompt,
    read_file,
)
from .ollama_client import (
    ModelInfo,
    OllamaError,
    ensure_server,
    is_server_up,
    list_models,
    model_available,
    pull_model,
    stream_chat,
)

try:  # Le glisser-déposer est optionnel : l'app doit rester utilisable sans tkdnd.
    from tkinterdnd2 import DND_FILES, TkinterDnD

    _HAS_DND = True
except Exception:  # noqa: BLE001 - dépend de l'environnement d'exécution
    DND_FILES = "DND_Files"
    TkinterDnD = None
    _HAS_DND = False


APP_TITLE = "myIA — Assistant local Qwen / Ollama"

BG = "#f3f4f6"
CARD = "#ffffff"
BORDER = "#e2e8f0"
TEXT = "#111827"
MUTED = "#6b7280"
ACCENT = "#2563eb"
ACCENT_DARK = "#1d4ed8"
OK = "#16a34a"
WARN = "#d97706"
DANGER = "#dc2626"
IDLE = "#94a3b8"

STATUS_COLORS = {
    "idle": IDLE,
    "starting": WARN,
    "ready": OK,
    "busy": ACCENT,
    "error": DANGER,
    "info": MUTED,
}

MODEL_NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:/-]*$")


def create_root() -> tuple[tk.Tk, bool]:
    """Crée la fenêtre racine, avec tkinterdnd2 si possible et repli propre."""

    if TkinterDnD is not None:
        try:
            return TkinterDnD.Tk(), True
        except Exception:  # noqa: BLE001 - tkdnd absent/cassé
            pass
    return tk.Tk(), False


class MyIAApp:
    """Contrôleur principal de l'application."""

    POLL_MS = 60
    MAX_POLL_PER_TICK = 800

    def __init__(self, root: tk.Tk, dnd_enabled: bool) -> None:
        self.root = root
        self.dnd_enabled = bool(dnd_enabled and _HAS_DND)
        self.settings = Settings.load()

        self.queue: "queue.Queue[tuple[Any, ...]]" = queue.Queue()
        self.worker: threading.Thread | None = None
        self.cancel_event = threading.Event()
        self.cancel_pull = threading.Event()
        self.server_stop = threading.Event()

        self.busy = False
        self.server_state = "idle"
        self.models: list[ModelInfo] = []
        self.files: list[LoadedFile] = []
        self.history: list[dict[str, str]] = []
        self._refreshing = False
        self._starting = False
        self._pulling = False
        self._loading = False
        self._model_user_edited = False
        self._pending_file_errors: list[str] = []

        self._configure_window()
        self._build_fonts()
        self._build_style()
        self._build_ui()
        self._register_dnd()
        self._bind_shortcuts()
        self._update_file_summary()

        self.root.protocol("WM_DELETE_WINDOW", self._on_close)
        self._set_connection("idle", "Vérification d'Ollama…")
        self._log_system(
            "myIA v1.0 — assistant local Qwen via Ollama. Aucune donnée ne quitte la machine."
        )
        self.root.after(self.POLL_MS, self._poll_queue)
        self.root.after(250, self._refresh_models_async)

    # ------------------------------------------------------------------
    # Construction de l'interface
    # ------------------------------------------------------------------
    def _configure_window(self) -> None:
        self.root.title(APP_TITLE)
        self.root.configure(bg=BG)
        self.root.minsize(1000, 660)
        self.root.update_idletasks()
        width, height = 1240, 830
        screen_w = self.root.winfo_screenwidth()
        screen_h = self.root.winfo_screenheight()
        x = max(0, (screen_w - width) // 2)
        y = max(0, (screen_h - height) // 3)
        self.root.geometry(f"{width}x{height}+{x}+{y}")

    def _build_fonts(self) -> None:
        families = set(tkfont.families(self.root))
        ui = "Segoe UI" if "Segoe UI" in families else ("Tahoma" if "Tahoma" in families else "Arial")
        mono = (
            "Cascadia Mono"
            if "Cascadia Mono" in families
            else ("Consolas" if "Consolas" in families else "Courier New")
        )
        self.ui_font = tkfont.Font(family=ui, size=10)
        self.ui_bold = tkfont.Font(family=ui, size=10, weight="bold")
        self.small_font = tkfont.Font(family=ui, size=9)
        self.small_bold = tkfont.Font(family=ui, size=9, weight="bold")
        self.section_font = tkfont.Font(family=ui, size=11, weight="bold")
        self.tiny_bold = tkfont.Font(family=ui, size=8, weight="bold")
        self.title_font = tkfont.Font(family=ui, size=20, weight="bold")
        self.subtitle_font = tkfont.Font(family=ui, size=9)
        self.mono_font = tkfont.Font(family=mono, size=10)

    def _build_style(self) -> None:
        style = ttk.Style(self.root)
        if "vista" in style.theme_names():
            try:
                style.theme_use("vista")
            except tk.TclError:
                pass
        style.configure("TButton", font=("Segoe UI", 9), padding=(10, 4))
        style.configure(
            "Treeview",
            font=("Segoe UI", 9),
            rowheight=24,
            background=CARD,
            fieldbackground=CARD,
            borderwidth=0,
        )
        style.configure("Treeview.Heading", font=("Segoe UI Semibold", 9))
        style.configure("TCombobox", padding=(6, 3))
        style.configure("TScrollbar", arrowsize=14)

    def _build_ui(self) -> None:
        header = tk.Frame(self.root, bg=BG)
        header.pack(fill="x", padx=22, pady=(18, 10))
        header.columnconfigure(0, weight=1)

        title_box = tk.Frame(header, bg=BG)
        title_box.grid(row=0, column=0, sticky="w")
        tk.Label(title_box, text="myIA", font=self.title_font, bg=BG, fg="#0f172a").pack(anchor="w")
        tk.Label(
            title_box,
            text="Assistant local · Ollama + Qwen · aucune donnée ne quitte la machine",
            font=self.subtitle_font,
            bg=BG,
            fg=MUTED,
        ).pack(anchor="w", pady=(2, 0))

        self.conn_label = tk.Label(header, text="● Arrêté", font=self.ui_bold, bg=BG, fg=IDLE)
        self.conn_label.grid(row=0, column=1, sticky="e")

        self._build_toolbar()
        self._build_main_area()
        self._build_input_area()
        self._build_status_bar()

    def _build_toolbar(self) -> None:
        toolbar = tk.Frame(self.root, bg=CARD, highlightbackground=BORDER, highlightthickness=1)
        toolbar.pack(fill="x", padx=22, pady=(0, 12))
        inner = tk.Frame(toolbar, bg=CARD)
        inner.pack(fill="x", padx=16, pady=12)
        inner.columnconfigure(1, weight=1)

        tk.Label(inner, text="MODÈLE QWEN", font=self.tiny_bold, bg=CARD, fg=MUTED).grid(
            row=0, column=0, sticky="w", padx=(0, 10)
        )
        self.model_var = tk.StringVar(value=self.settings.model)
        self.model_combo = ttk.Combobox(inner, textvariable=self.model_var, height=12)
        self.model_combo.grid(row=0, column=1, sticky="ew")
        self.model_combo.bind("<<ComboboxSelected>>", self._on_model_changed)
        self.model_combo.bind("<Return>", self._on_model_changed)

        self.refresh_btn = ttk.Button(inner, text="Actualiser", command=self._refresh_models_async)
        self.refresh_btn.grid(row=0, column=2, padx=(8, 0))

        self.start_btn = self._accent_button(
            inner, "Démarrer Qwen / Ollama", self._start_ollama_async
        )
        self.start_btn.grid(row=0, column=3, padx=(8, 0))

        self.pull_btn = ttk.Button(
            inner, text="Télécharger le modèle", command=self._pull_model_async
        )
        self.pull_btn.grid(row=0, column=4, padx=(8, 0))

        tk.Label(
            inner,
            text="Le nom doit correspondre à « ollama list » (ex. qwen2.5:7b, qwen3.8:27b).",
            font=self.small_font,
            bg=CARD,
            fg=MUTED,
        ).grid(row=1, column=0, columnspan=5, sticky="w", pady=(7, 0))

    def _build_main_area(self) -> None:
        main = ttk.Panedwindow(self.root, orient="horizontal")
        main.pack(fill="both", expand=True, padx=22)

        # ----- Conversation -------------------------------------------------
        chat_card = tk.Frame(main, bg=CARD, highlightbackground=BORDER, highlightthickness=1)
        main.add(chat_card, weight=4)
        chat_card.rowconfigure(1, weight=1)
        chat_card.columnconfigure(0, weight=1)

        chat_head = tk.Frame(chat_card, bg=CARD)
        chat_head.grid(row=0, column=0, sticky="ew", padx=14, pady=(10, 6))
        tk.Label(chat_head, text="Conversation", font=self.section_font, bg=CARD, fg=TEXT).pack(
            side="left"
        )
        self._ghost_button(chat_head, "Effacer", self._clear_conversation).pack(
            side="right", padx=(6, 0)
        )
        self._ghost_button(chat_head, "Copier", self._copy_conversation).pack(side="right")

        chat_body = tk.Frame(chat_card, bg=CARD)
        chat_body.grid(row=1, column=0, sticky="nsew", padx=10, pady=(0, 10))
        chat_body.rowconfigure(0, weight=1)
        chat_body.columnconfigure(0, weight=1)

        self.chat = tk.Text(
            chat_body,
            wrap="word",
            state="disabled",
            relief="flat",
            bd=0,
            bg="#ffffff",
            fg=TEXT,
            font=self.ui_font,
            padx=8,
            pady=6,
            spacing1=1,
            spacing3=4,
            selectbackground="#bfdbfe",
            selectforeground="#0f172a",
        )
        self.chat.grid(row=0, column=0, sticky="nsew")
        chat_scroll = ttk.Scrollbar(chat_body, orient="vertical", command=self.chat.yview)
        chat_scroll.grid(row=0, column=1, sticky="ns")
        self.chat.configure(yscrollcommand=chat_scroll.set)
        self._configure_chat_tags()

        # ----- Fichiers joints ---------------------------------------------
        files_card = tk.Frame(main, bg=CARD, highlightbackground=BORDER, highlightthickness=1)
        main.add(files_card, weight=1)
        files_card.columnconfigure(0, weight=1)
        files_card.rowconfigure(2, weight=1)

        files_head = tk.Frame(files_card, bg=CARD)
        files_head.grid(row=0, column=0, sticky="ew", padx=14, pady=(10, 6))
        tk.Label(files_head, text="Fichiers joints", font=self.section_font, bg=CARD, fg=TEXT).pack(
            side="left"
        )
        self.file_count_label = tk.Label(files_head, text="0 fichier(s)", font=self.small_font, bg=CARD, fg=MUTED)
        self.file_count_label.pack(side="right")

        self.drop_zone = tk.Label(
            files_card,
            text="Glissez-déposez vos fichiers ici\nou cliquez pour parcourir",
            font=self.small_font,
            bg="#f8fafc",
            fg="#64748b",
            justify="center",
            relief="groove",
            bd=1,
            padx=10,
            pady=14,
            cursor="hand2",
        )
        self.drop_zone.grid(row=1, column=0, sticky="ew", padx=12, pady=(0, 8))
        self.drop_zone.bind("<Button-1>", lambda _event: self._browse_files())

        tree_body = tk.Frame(files_card, bg=CARD)
        tree_body.grid(row=2, column=0, sticky="nsew", padx=12)
        tree_body.rowconfigure(0, weight=1)
        tree_body.columnconfigure(0, weight=1)

        self.file_tree = ttk.Treeview(
            tree_body,
            columns=("name", "type", "size", "state"),
            show="headings",
            height=8,
            selectmode="extended",
        )
        self.file_tree.heading("name", text="Fichier")
        self.file_tree.heading("type", text="Type")
        self.file_tree.heading("size", text="Taille")
        self.file_tree.heading("state", text="État")
        self.file_tree.column("name", width=150, minwidth=100, stretch=True)
        self.file_tree.column("type", width=58, minwidth=50, stretch=False, anchor="center")
        self.file_tree.column("size", width=60, minwidth=50, stretch=False, anchor="e")
        self.file_tree.column("state", width=64, minwidth=50, stretch=False, anchor="center")
        self.file_tree.grid(row=0, column=0, sticky="nsew")
        files_scroll = ttk.Scrollbar(tree_body, orient="vertical", command=self.file_tree.yview)
        files_scroll.grid(row=0, column=1, sticky="ns")
        self.file_tree.configure(yscrollcommand=files_scroll.set)
        self.file_tree.tag_configure("odd", background="#f8fafc")
        self.file_tree.bind("<Double-1>", self._preview_file)
        self.file_tree.bind("<Delete>", lambda _event: self._remove_selected_files())

        file_buttons = tk.Frame(files_card, bg=CARD)
        file_buttons.grid(row=3, column=0, sticky="ew", padx=12, pady=(8, 0))
        self._ghost_button(file_buttons, "Parcourir…", self._browse_files).pack(side="left")
        self._ghost_button(file_buttons, "Retirer", self._remove_selected_files).pack(
            side="left", padx=(6, 0)
        )
        self._ghost_button(file_buttons, "Tout retirer", self._clear_files).pack(
            side="left", padx=(6, 0)
        )

        self.files_hint = tk.Label(
            files_card,
            text="",
            font=self.small_font,
            bg=CARD,
            fg=MUTED,
            justify="left",
            anchor="w",
            wraplength=310,
        )
        self.files_hint.grid(row=4, column=0, sticky="ew", padx=14, pady=(8, 12))

    def _build_input_area(self) -> None:
        input_card = tk.Frame(self.root, bg=CARD, highlightbackground=BORDER, highlightthickness=1)
        input_card.pack(fill="x", padx=22, pady=(10, 8))
        input_card.columnconfigure(0, weight=1)

        top = tk.Frame(input_card, bg=CARD)
        top.grid(row=0, column=0, columnspan=2, sticky="ew", padx=14, pady=(8, 4))
        tk.Label(top, text="Votre message", font=self.small_bold, bg=CARD, fg="#374151").pack(
            side="left"
        )
        tk.Label(
            top,
            text="Ctrl+Entrée pour envoyer · Échap pour arrêter",
            font=self.small_font,
            bg=CARD,
            fg=MUTED,
        ).pack(side="right")

        text_body = tk.Frame(input_card, bg=CARD)
        text_body.grid(row=1, column=0, sticky="nsew", padx=(14, 8), pady=(0, 12))
        text_body.rowconfigure(0, weight=1)
        text_body.columnconfigure(0, weight=1)

        self.input_text = tk.Text(
            text_body,
            height=4,
            wrap="word",
            relief="flat",
            bd=0,
            highlightthickness=1,
            highlightbackground="#d1d5db",
            highlightcolor="#93c5fd",
            bg="#ffffff",
            fg=TEXT,
            font=self.ui_font,
            padx=10,
            pady=8,
            insertbackground=ACCENT,
        )
        self.input_text.grid(row=0, column=0, sticky="nsew")
        input_scroll = ttk.Scrollbar(text_body, orient="vertical", command=self.input_text.yview)
        input_scroll.grid(row=0, column=1, sticky="ns")
        self.input_text.configure(yscrollcommand=input_scroll.set)

        actions = tk.Frame(input_card, bg=CARD)
        actions.grid(row=1, column=1, sticky="ns", padx=(0, 14), pady=(0, 12))
        self.send_btn = self._accent_button(actions, "Envoyer", self._send_message)
        self.send_btn.pack(fill="x")
        self.stop_btn = tk.Button(
            actions,
            text="Stop",
            command=self._stop_generation,
            state="disabled",
            bg="#e5e7eb",
            fg="#374151",
            disabledforeground="#9ca3af",
            activebackground="#d1d5db",
            activeforeground="#111827",
            relief="flat",
            bd=0,
            padx=14,
            pady=6,
            font=self.ui_font,
            cursor="hand2",
        )
        self.stop_btn.pack(fill="x", pady=(6, 0))
        self._set_send_enabled(True)

    def _build_status_bar(self) -> None:
        status = tk.Frame(self.root, bg=BG)
        status.pack(fill="x", padx=24, pady=(0, 10))
        self.status_label = tk.Label(
            status, text="Prêt.", font=self.small_font, bg=BG, fg=MUTED, anchor="w"
        )
        self.status_label.pack(side="left")
        self.context_label = tk.Label(
            status, text="", font=self.small_font, bg=BG, fg=MUTED, anchor="e"
        )
        self.context_label.pack(side="right")

    def _configure_chat_tags(self) -> None:
        self.chat.tag_configure(
            "role_user", font=self.ui_bold, foreground="#1d4ed8", spacing1=12, spacing3=3
        )
        self.chat.tag_configure(
            "role_assistant", font=self.ui_bold, foreground="#047857", spacing1=12, spacing3=3
        )
        self.chat.tag_configure(
            "role_system", font=self.small_font, foreground="#6b7280", spacing1=6, spacing3=2
        )
        self.chat.tag_configure(
            "role_error", font=self.ui_bold, foreground="#b91c1c", spacing1=12, spacing3=2
        )
        self.chat.tag_configure("role_error_body", font=self.ui_font, foreground="#b91c1c")
        self.chat.tag_configure("body", font=self.ui_font, foreground=TEXT)
        self.chat.tag_configure("meta", font=self.small_font, foreground="#9ca3af", spacing1=6)

    def _accent_button(self, parent: tk.Misc, text: str, command) -> tk.Button:
        return tk.Button(
            parent,
            text=text,
            command=command,
            bg=ACCENT,
            fg="#ffffff",
            activebackground=ACCENT_DARK,
            activeforeground="#ffffff",
            disabledforeground="#dbeafe",
            relief="flat",
            bd=0,
            padx=14,
            pady=6,
            font=self.ui_bold,
            cursor="hand2",
        )

    def _ghost_button(self, parent: tk.Misc, text: str, command) -> tk.Button:
        return tk.Button(
            parent,
            text=text,
            command=command,
            bg="#f1f5f9",
            fg="#1f2937",
            activebackground="#e2e8f0",
            activeforeground="#111827",
            relief="flat",
            bd=0,
            padx=12,
            pady=5,
            font=self.ui_font,
            cursor="hand2",
        )

    # ------------------------------------------------------------------
    # Glisser-déposer et fichiers
    # ------------------------------------------------------------------
    def _register_dnd(self) -> None:
        if not self.dnd_enabled:
            self._set_dnd_hint(False)
            return
        registered = 0
        for widget in (self.root, self.drop_zone, self.chat, self.file_tree, self.input_text):
            try:
                widget.drop_target_register(DND_FILES)  # type: ignore[attr-defined]
                widget.dnd_bind("<<Drop>>", self._on_drop)  # type: ignore[attr-defined]
                registered += 1
            except Exception:  # noqa: BLE001
                continue
        if registered == 0:
            self.dnd_enabled = False
        self._set_dnd_hint(self.dnd_enabled)

    def _set_dnd_hint(self, enabled: bool) -> None:
        if not hasattr(self, "drop_zone"):
            return
        if enabled:
            text = "Glissez-déposez vos fichiers ici\nou cliquez pour parcourir"
            color = "#64748b"
        else:
            text = "Glisser-déposer indisponible\nCliquez pour parcourir un fichier"
            color = "#b45309"
        self.drop_zone.configure(text=text, fg=color)

    def _on_drop(self, event) -> None:
        raw = getattr(event, "data", "") or ""
        try:
            paths = list(self.root.tk.splitlist(raw))
        except Exception:  # noqa: BLE001
            paths = [raw]
        cleaned: list[str] = []
        for item in paths:
            candidate = str(item).strip()
            if candidate.startswith("{") and candidate.endswith("}"):
                candidate = candidate[1:-1]
            if candidate:
                cleaned.append(candidate)
        if cleaned:
            self._load_paths_async(cleaned)

    def _browse_files(self) -> None:
        patterns = " ".join("*" + extension for extension in sorted(SUPPORTED_EXTENSIONS))
        selected = filedialog.askopenfilenames(
            parent=self.root,
            title="Choisir un ou plusieurs fichiers à analyser",
            filetypes=[
                ("Fichiers pris en charge", patterns),
                ("Tous les fichiers", "*.*"),
            ],
        )
        if selected:
            self._load_paths_async(list(selected))

    def _load_paths_async(self, paths: Sequence[str]) -> None:
        if self._loading:
            self._set_status("Une lecture de fichiers est déjà en cours…", "starting")
            return
        unique_paths = list(dict.fromkeys(str(path) for path in paths if str(path).strip()))
        if not unique_paths:
            return

        self._loading = True
        budget = max(1_000, int(self.settings.max_file_chars))
        self._set_status(f"Lecture de {len(unique_paths)} fichier(s)…", "starting")
        targets = [Path(path).expanduser() for path in unique_paths]

        def work() -> None:
            loaded = 0
            for path in targets:
                try:
                    if path.is_dir():
                        count = 0
                        for child in sorted(path.iterdir()):
                            if count >= 20:
                                break
                            if not child.is_file():
                                continue
                            if child.suffix.lower() not in SUPPORTED_EXTENSIONS:
                                continue
                            try:
                                item = read_file(child, budget)
                            except FileLoadError as exc:
                                self.queue.put(("file_error", child.name, str(exc)))
                                continue
                            self.queue.put(("file", item))
                            count += 1
                            loaded += 1
                        if count >= 20:
                            self.queue.put(
                                ("file_error", path.name, "Dossier limité aux 20 premiers fichiers.")
                            )
                        if count == 0:
                            self.queue.put(
                                (
                                    "file_error",
                                    path.name,
                                    "Aucun fichier pris en charge dans ce dossier.",
                                )
                            )
                    elif path.is_file():
                        item = read_file(path, budget)
                        self.queue.put(("file", item))
                        loaded += 1
                    else:
                        self.queue.put(("file_error", path.name, "Chemin introuvable."))
                except FileLoadError as exc:
                    self.queue.put(("file_error", path.name, str(exc)))
                except Exception as exc:  # noqa: BLE001
                    self.queue.put(("file_error", path.name, f"Erreur inattendue : {exc}"))
            self.queue.put(("files_done", loaded))

        threading.Thread(target=work, daemon=True).start()

    def _on_file_loaded(self, item: LoadedFile) -> None:
        for existing in self.files:
            if existing.path == item.path:
                self._set_status(f"« {item.name} » est déjà joint.", "starting")
                return
        self.files.append(item)
        self._refresh_file_tree()
        self._update_file_summary()
        detail = f"« {item.name} » chargé ({item.kind}, {item.display_size})"
        if item.truncated:
            detail += " — contenu tronqué."
        self._set_status(detail, "ready")

    def _refresh_file_tree(self) -> None:
        for row in self.file_tree.get_children():
            self.file_tree.delete(row)
        for index, item in enumerate(self.files):
            tags: tuple[str, ...] = ("odd",) if index % 2 else ()
            self.file_tree.insert(
                "",
                "end",
                iid=str(index),
                values=(
                    item.name,
                    item.kind,
                    item.display_size,
                    "tronqué" if item.truncated else "OK",
                ),
                tags=tags,
            )

    def _update_file_summary(self) -> None:
        total = sum(len(item.text) for item in self.files)
        budget = max(1, int(self.settings.max_total_context_chars))
        percent = min(999, round(total * 100 / budget))
        self.file_count_label.configure(text=f"{len(self.files)} fichier(s)")
        self.files_hint.configure(
            text=(
                "Formats : txt, csv, json, md, py, log, pdf, xlsx, docx\n"
                f"Contexte : {total} / {budget} caractères ({percent} %)"
            )
        )
        self.context_label.configure(text=f"Contexte fichiers : {total} / {budget} caractères")

    def _remove_selected_files(self) -> None:
        selection = self.file_tree.selection()
        if not selection:
            self._set_status("Sélectionnez d'abord un fichier dans la liste.", "starting")
            return
        indices = sorted((int(iid) for iid in selection), reverse=True)
        for index in indices:
            if 0 <= index < len(self.files):
                del self.files[index]
        self._refresh_file_tree()
        self._update_file_summary()
        self._set_status("Fichier(s) retiré(s) du contexte.", "idle")

    def _clear_files(self) -> None:
        if not self.files:
            return
        self.files.clear()
        self._refresh_file_tree()
        self._update_file_summary()
        self._set_status("Tous les fichiers ont été retirés.", "idle")

    def _preview_file(self, _event=None) -> None:
        selection = self.file_tree.selection()
        if not selection:
            return
        try:
            item = self.files[int(selection[0])]
        except (ValueError, IndexError):
            return

        window = tk.Toplevel(self.root)
        window.title(f"Aperçu — {item.name}")
        window.geometry("860x620")
        window.configure(bg=CARD)
        window.transient(self.root)

        header = tk.Frame(window, bg=CARD)
        header.pack(fill="x", padx=16, pady=(12, 8))
        tk.Label(
            header,
            text=f"{item.name}  ·  {item.kind}  ·  {item.display_size}",
            font=self.ui_bold,
            bg=CARD,
            fg=TEXT,
            anchor="w",
        ).pack(side="left")
        tk.Button(
            header,
            text="Fermer",
            command=window.destroy,
            bg="#f1f5f9",
            fg="#1f2937",
            relief="flat",
            bd=0,
            padx=12,
            pady=4,
            font=self.ui_font,
            cursor="hand2",
        ).pack(side="right")

        if item.truncated:
            tk.Label(
                window,
                text="Aperçu du contenu tronqué envoyé au modèle.",
                font=self.small_font,
                bg=CARD,
                fg=WARN,
                anchor="w",
            ).pack(fill="x", padx=16)

        body = tk.Frame(window, bg=CARD)
        body.pack(fill="both", expand=True, padx=12, pady=10)
        body.rowconfigure(0, weight=1)
        body.columnconfigure(0, weight=1)

        viewer = tk.Text(
            body,
            wrap="word",
            font=self.mono_font,
            bg="#f8fafc",
            fg=TEXT,
            relief="flat",
            padx=10,
            pady=8,
        )
        viewer.grid(row=0, column=0, sticky="nsew")
        scroll = ttk.Scrollbar(body, orient="vertical", command=viewer.yview)
        scroll.grid(row=0, column=1, sticky="ns")
        viewer.configure(yscrollcommand=scroll.set)
        viewer.insert("1.0", item.text[:200_000])
        viewer.configure(state="disabled")
        window.bind("<Escape>", lambda _event: window.destroy())

    # ------------------------------------------------------------------
    # Serveur Ollama et modèles
    # ------------------------------------------------------------------
    def _set_connection(self, state: str, detail: str | None = None) -> None:
        mapping = {
            "idle": ("● Arrêté", IDLE),
            "starting": ("● Démarrage en cours…", WARN),
            "ready": ("● Prêt / Connecté", OK),
            "error": ("● Erreur", DANGER),
        }
        text, color = mapping.get(state, mapping["idle"])
        self.conn_label.configure(text=text, fg=color)
        self.server_state = state
        if detail:
            self._set_status(detail, state)

    def _set_status(self, text: str, kind: str = "info") -> None:
        color = STATUS_COLORS.get(kind, MUTED)
        one_line = " ".join(str(text).split())
        if len(one_line) > 170:
            one_line = one_line[:167] + "…"
        try:
            self.status_label.configure(text=one_line or "Prêt.", fg=color)
        except tk.TclError:
            pass

    def _refresh_models_async(self) -> None:
        if self._refreshing:
            return
        self._refreshing = True
        self.refresh_btn.configure(state="disabled")
        host = self.settings.host

        def work() -> None:
            try:
                if not is_server_up(host):
                    self.queue.put(("models_clear",))
                    self.queue.put(
                        (
                            "connection",
                            "idle",
                            "Arrêté — cliquez sur « Démarrer Qwen / Ollama ».",
                        )
                    )
                    return
                models = list_models(host)
                self.queue.put(("models", models, ""))
                self.queue.put(("connection", "ready", None))
            except OllamaError as exc:
                self.queue.put(("models", [], str(exc)))
                self.queue.put(("connection", "error", None))
            except Exception as exc:  # noqa: BLE001
                self.queue.put(("models", [], f"Erreur inattendue : {exc}"))
                self.queue.put(("connection", "error", None))
            finally:
                self.queue.put(("refresh_done",))

        threading.Thread(target=work, daemon=True).start()

    def _start_ollama_async(self) -> None:
        if self._starting:
            return
        self._starting = True
        self.start_btn.configure(state="disabled")
        self._set_connection("starting", "Démarrage en cours…")
        host = self.settings.host

        def work() -> None:
            try:
                ensure_server(
                    host,
                    lambda text: self.queue.put(("status", text)),
                    self.server_stop,
                    timeout=60.0,
                )
                models = list_models(host)
                self.queue.put(("start_done", True, "Serveur Ollama prêt."))
                self.queue.put(("models", models, ""))
                self.queue.put(("connection", "ready", None))
            except OllamaError as exc:
                self.queue.put(("start_done", False, str(exc)))
                self.queue.put(("connection", "error", None))
            except Exception as exc:  # noqa: BLE001
                self.queue.put(("start_done", False, f"Erreur inattendue : {exc}"))
                self.queue.put(("connection", "error", None))

        threading.Thread(target=work, daemon=True).start()

    def _apply_models(self, models: list[ModelInfo], error: str) -> None:
        self.models = list(models or [])
        names = [model.name for model in self.models]
        self.model_combo.configure(values=names)

        if error:
            self._set_status(error, "error")
            return
        if not names:
            self._set_status(
                "Aucun modèle installé. Cliquez sur « Télécharger le modèle ».", "error"
            )
            return

        current = self.model_var.get().strip()
        if not current:
            pick = self._preferred_model(names)
            self.model_var.set(pick)
            self.settings.model = pick
            self.settings.save()
            self._set_status(f"{len(names)} modèle(s) disponible(s) · {pick}", "ready")
            return

        if not model_available(names, current):
            if not self._model_user_edited:
                pick = self._preferred_model(names)
                self.model_var.set(pick)
                self.settings.model = pick
                self.settings.save()
                self._set_status(
                    f"Modèle « {current} » absent — sélection automatique de « {pick} ».",
                    "starting",
                )
            else:
                self._set_status(
                    f"Modèle « {current} » introuvable localement. "
                    "Téléchargez-le ou choisissez un autre modèle.",
                    "error",
                )
            return

        self._set_status(f"{len(names)} modèle(s) disponible(s) · {current}", "ready")

    @staticmethod
    def _preferred_model(names: Sequence[str]) -> str:
        for name in names:
            if "qwen" in name.lower():
                return name
        return names[0]

    def _on_model_changed(self, _event=None) -> None:
        self._model_user_edited = True
        name = self.model_var.get().strip()
        if not name:
            return
        if name != self.settings.model:
            self.settings.model = name
            self.settings.save()
        self._set_status(f"Modèle sélectionné : {name}", "idle")

    def _pull_model_async(self) -> None:
        if self._pulling:
            return
        if self.server_state != "ready":
            messagebox.showwarning(
                "Serveur arrêté",
                "Démarrez d'abord Ollama avec le bouton « Démarrer Qwen / Ollama ».",
                parent=self.root,
            )
            return
        name = self.model_var.get().strip()
        if not name:
            messagebox.showwarning(
                "Modèle manquant", "Indiquez le nom du modèle à télécharger.", parent=self.root
            )
            return
        if not MODEL_NAME_RE.match(name):
            messagebox.showwarning(
                "Nom invalide",
                "Le nom du modèle ne doit contenir que des lettres, chiffres et . _ : / -",
                parent=self.root,
            )
            return
        if not messagebox.askyesno(
            "Télécharger le modèle",
            f"Télécharger « {name} » depuis le registre Ollama ?\n\n"
            "Le téléchargement peut prendre plusieurs minutes (plusieurs Go).",
            parent=self.root,
        ):
            return

        self._pulling = True
        self.pull_btn.configure(state="disabled")
        self.cancel_pull.clear()
        self._set_status(f"Téléchargement de {name}…", "starting")
        host = self.settings.host

        def work() -> None:
            try:
                pull_model(
                    host,
                    name,
                    lambda text: self.queue.put(("pull_progress", text)),
                    self.cancel_pull,
                )
                self.queue.put(("pull_done", True, f"Modèle « {name} » téléchargé."))
                try:
                    models = list_models(host)
                    self.queue.put(("models", models, ""))
                    self.queue.put(("connection", "ready", None))
                except OllamaError:
                    pass
            except OllamaError as exc:
                self.queue.put(("pull_done", False, str(exc)))
            except Exception as exc:  # noqa: BLE001
                self.queue.put(("pull_done", False, f"Erreur inattendue : {exc}"))

        threading.Thread(target=work, daemon=True).start()

    # ------------------------------------------------------------------
    # Conversation
    # ------------------------------------------------------------------
    def _append_chat(self, text: str, *tags: str) -> None:
        self.chat.configure(state="normal")
        self.chat.insert("end", text, tags)
        self.chat.configure(state="disabled")
        self.chat.see("end")

    def _append_chunk(self, text: str) -> None:
        at_bottom = self.chat.yview()[1] >= 0.995
        self.chat.configure(state="normal")
        self.chat.insert("end", text, ("body",))
        self.chat.configure(state="disabled")
        if at_bottom:
            self.chat.see("end")

    def _log_system(self, text: str) -> None:
        stamp = time.strftime("%H:%M")
        self._append_chat(f"[{stamp}] {text}\n", "role_system")

    def _log_error(self, text: str) -> None:
        self._append_chat("\n⚠ Erreur\n", "role_error")
        self._append_chat(str(text).rstrip() + "\n\n", "role_error_body")

    def _copy_conversation(self) -> None:
        try:
            if self.chat.tag_ranges("sel"):
                content = self.chat.get("sel.first", "sel.last")
            else:
                content = self.chat.get("1.0", "end-1c")
            self.root.clipboard_clear()
            self.root.clipboard_append(content)
            self.root.update_idletasks()
            self._set_status("Conversation copiée dans le presse-papiers.", "ready")
        except tk.TclError as exc:
            self._set_status(f"Copie impossible : {exc}", "error")

    def _clear_conversation(self) -> None:
        if self.busy:
            self._set_status("Arrêtez la génération avant d'effacer.", "starting")
            return
        if self.history and not messagebox.askyesno(
            "Effacer la conversation",
            "Effacer tout l'historique de la conversation ?",
            parent=self.root,
        ):
            return
        self.chat.configure(state="normal")
        self.chat.delete("1.0", "end")
        self.chat.configure(state="disabled")
        self.history.clear()
        self._log_system("Conversation effacée.")
        self._set_status("Conversation effacée.", "idle")

    def _set_send_enabled(self, enabled: bool) -> None:
        self.send_btn.configure(
            state="normal" if enabled else "disabled",
            bg=ACCENT if enabled else "#93c5fd",
            cursor="hand2" if enabled else "arrow",
        )

    def _send_message(self, _event=None) -> str:
        if self.busy:
            self._set_status("Génération en cours… utilisez « Stop » (Échap).", "starting")
            return "break"
        if self._pulling:
            self._set_status("Téléchargement de modèle en cours…", "starting")
            return "break"

        text = self.input_text.get("1.0", "end-1c").strip()
        if not text:
            self._set_status("Saisissez d'abord un message.", "error")
            self.input_text.focus_set()
            return "break"
        if self.server_state != "ready":
            self._log_error(
                "Le serveur Ollama n'est pas connecté. Cliquez sur "
                "« Démarrer Qwen / Ollama » puis réessayez."
            )
            self._set_status("Serveur Ollama non connecté.", "error")
            return "break"

        model = self.model_var.get().strip()
        if not model:
            messagebox.showwarning(
                "Modèle manquant",
                "Indiquez le nom du modèle Qwen à utiliser (ex. qwen2.5:7b).",
                parent=self.root,
            )
            return "break"
        if self.models and not model_available([item.name for item in self.models], model):
            self._log_error(
                f"Le modèle « {model} » n'est pas disponible localement.\n"
                "Cliquez sur « Télécharger le modèle » ou exécutez : "
                f"ollama pull {model}"
            )
            self._set_status(f"Modèle « {model} » introuvable.", "error")
            return "break"

        self.settings.model = model
        self.settings.save()
        self.input_text.delete("1.0", "end")
        self._start_generation(text, model)
        return "break"

    def _build_messages(self) -> list[dict[str, str]]:
        system_parts: list[str] = []
        prompt = self.settings.system_prompt.strip()
        if prompt:
            system_parts.append(prompt)
        file_context = format_files_for_prompt(
            self.files, int(self.settings.max_total_context_chars)
        )
        if file_context:
            system_parts.append(file_context)

        messages: list[dict[str, str]] = []
        if system_parts:
            messages.append({"role": "system", "content": "\n\n".join(system_parts)})
        messages.extend(self._trimmed_history())
        return messages

    def _trimmed_history(self) -> list[dict[str, str]]:
        message_limit = max(2, int(self.settings.max_history_messages))
        char_budget = max(1_000, int(self.settings.max_history_chars))
        entries = self.history[-message_limit:]
        selected: list[dict[str, str]] = []
        used = 0
        for entry in reversed(entries):
            content = str(entry.get("content", ""))
            if selected and used + len(content) > char_budget:
                break
            selected.append(dict(entry))
            used += len(content)
        selected.reverse()
        return selected

    def _start_generation(self, user_text: str, model: str) -> None:
        self.busy = True
        self._set_send_enabled(False)
        self.stop_btn.configure(state="normal")
        self.cancel_event = threading.Event()
        self._set_status(f"Génération avec {model}…", "busy")

        self.history.append({"role": "user", "content": user_text})
        stamp = time.strftime("%H:%M")
        self._append_chat(f"Vous · {stamp}\n", "role_user")
        self._append_chat(user_text + "\n", "body")
        self._append_chat(f"Qwen · {stamp}\n", "role_assistant")

        messages = self._build_messages()
        options = {
            "temperature": float(self.settings.temperature),
            "num_ctx": int(self.settings.num_ctx),
        }
        host = self.settings.host
        cancel = self.cancel_event
        started = time.monotonic()

        def work() -> None:
            chunks: list[str] = []
            try:
                for chunk in stream_chat(
                    host, model, messages, options=options, cancel_event=cancel
                ):
                    chunks.append(chunk)
                    self.queue.put(("chunk", chunk))
                elapsed = time.monotonic() - started
                full_text = "".join(chunks)
                if cancel.is_set():
                    self.queue.put(("stream_cancelled", full_text, elapsed))
                else:
                    self.queue.put(("stream_done", full_text, elapsed))
            except OllamaError as exc:
                self.queue.put(("stream_error", str(exc), "".join(chunks)))
            except Exception as exc:  # noqa: BLE001
                self.queue.put(
                    ("stream_error", f"Erreur inattendue : {exc}", "".join(chunks))
                )

        self.worker = threading.Thread(target=work, daemon=True)
        self.worker.start()

    def _stop_generation(self) -> None:
        if not self.busy:
            return
        self.cancel_event.set()
        self._set_status("Arrêt demandé…", "starting")
        self.stop_btn.configure(state="disabled")

    def _finish_generation(
        self,
        full_text: str,
        elapsed: float | None,
        cancelled: bool = False,
        error: str | None = None,
    ) -> None:
        self.busy = False
        self._set_send_enabled(True)
        self.stop_btn.configure(state="disabled")

        if elapsed is not None and not error:
            if cancelled:
                note = f"\n\n— Génération interrompue après {elapsed:.1f} s"
            else:
                speed = len(full_text) / elapsed if elapsed > 0 else 0
                note = (
                    f"\n\n— {len(full_text)} caractères en {elapsed:.1f} s "
                    f"({speed:.0f} car./s)"
                )
            self._append_chat(note + "\n", "meta")

        if error:
            self._append_chat(f"\n⚠ {error.strip()}\n", "role_error_body")
            if full_text.strip():
                self.history.append({"role": "assistant", "content": full_text.strip()})
            self._set_status("Erreur de génération — voir la conversation.", "error")
        elif cancelled:
            if full_text.strip():
                self.history.append({"role": "assistant", "content": full_text.strip()})
            self._set_status("Génération interrompue.", "idle")
        else:
            assistant_text = full_text.strip()
            if assistant_text:
                self.history.append({"role": "assistant", "content": assistant_text})
            else:
                self._append_chat("\n(Le modèle n'a renvoyé aucun texte.)\n", "role_error_body")
            self._set_status("Réponse terminée.", "ready")

        self._trim_history_memory()
        self.input_text.focus_set()

    def _trim_history_memory(self) -> None:
        max_entries = max(40, int(self.settings.max_history_messages) * 2)
        if len(self.history) > max_entries:
            self.history = self.history[-max_entries:]

    # ------------------------------------------------------------------
    # Boucle d'événements inter-threads
    # ------------------------------------------------------------------
    def _poll_queue(self) -> None:
        try:
            if not self.root.winfo_exists():
                return
        except tk.TclError:
            return

        chunks: list[str] = []
        try:
            for _ in range(self.MAX_POLL_PER_TICK):
                message = self.queue.get_nowait()
                if message and message[0] == "chunk":
                    chunks.append(str(message[1]))
                    continue
                if chunks:
                    self._append_chunk("".join(chunks))
                    chunks.clear()
                try:
                    self._handle_message(message)
                except Exception as exc:  # noqa: BLE001
                    self._set_status(f"Erreur interne : {exc}", "error")
        except queue.Empty:
            pass
        finally:
            if chunks:
                self._append_chunk("".join(chunks))
            try:
                self.root.after(self.POLL_MS, self._poll_queue)
            except tk.TclError:
                pass

    def _handle_message(self, message: tuple[Any, ...]) -> None:
        kind = message[0]

        if kind == "status":
            self._set_status(message[1], "starting")
        elif kind == "connection":
            self._set_connection(message[1], message[2] if len(message) > 2 else None)
        elif kind == "models":
            self._apply_models(message[1], message[2])
        elif kind == "models_clear":
            self.models = []
            self.model_combo.configure(values=[])
        elif kind == "refresh_done":
            self._refreshing = False
            self.refresh_btn.configure(state="normal")
        elif kind == "start_done":
            self._starting = False
            self.start_btn.configure(state="normal")
            ok, detail = message[1], message[2]
            if ok:
                self._set_status(detail, "ready")
            else:
                self._set_status("Échec du démarrage d'Ollama.", "error")
                self._log_error(detail)
                messagebox.showerror("Ollama", detail, parent=self.root)
        elif kind == "file":
            self._on_file_loaded(message[1])
        elif kind == "file_error":
            self._pending_file_errors.append(f"« {message[1]} » : {message[2]}")
            self._set_status(f"Fichier ignoré : {message[1]}", "error")
        elif kind == "files_done":
            self._loading = False
            count = int(message[1])
            errors = self._pending_file_errors
            self._pending_file_errors = []
            if count:
                self._set_status(f"{count} fichier(s) chargé(s) dans le contexte.", "ready")
            else:
                self._set_status("Aucun fichier chargé.", "error")
            if errors:
                summary = "\n\n".join(errors[:8])
                if len(errors) > 8:
                    summary += f"\n\n… et {len(errors) - 8} autre(s)."
                messagebox.showwarning("Fichiers ignorés", summary, parent=self.root)
        elif kind == "pull_progress":
            self._set_status(message[1], "starting")
        elif kind == "pull_done":
            self._pulling = False
            self.pull_btn.configure(state="normal")
            ok, detail = message[1], message[2]
            if ok:
                self._set_status(detail, "ready")
            else:
                self._set_status("Téléchargement échoué.", "error")
                messagebox.showerror("Téléchargement du modèle", detail, parent=self.root)
        elif kind == "chunk":
            self._append_chunk(str(message[1]))
        elif kind == "stream_done":
            self._finish_generation(message[1], message[2])
        elif kind == "stream_cancelled":
            self._finish_generation(message[1], message[2], cancelled=True)
        elif kind == "stream_error":
            self._finish_generation(message[2], None, error=message[1])

    # ------------------------------------------------------------------
    # Fermeture
    # ------------------------------------------------------------------
    def _bind_shortcuts(self) -> None:
        for sequence in ("<Control-Return>", "<Control-KP_Enter>"):
            self.root.bind(sequence, self._send_message)
            self.input_text.bind(sequence, self._send_message)
        self.root.bind("<Escape>", lambda _event: self._stop_generation())
        self.root.bind("<F5>", lambda _event: self._refresh_models_async())

    def _on_close(self) -> None:
        if self.busy and not messagebox.askyesno(
            "Quitter myIA",
            "Une génération est en cours. Quitter quand même ?",
            parent=self.root,
        ):
            return
        self.server_stop.set()
        self.cancel_event.set()
        self.cancel_pull.set()
        try:
            self.root.destroy()
        except tk.TclError:
            pass
