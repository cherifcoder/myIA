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
from tkinter import filedialog, messagebox, simpledialog, ttk
from typing import Any, Sequence

from . import __version__
from .config import Settings
from .data_stats import (
    TABULAR_EXTENSIONS,
    StatsError,
    StatsReport,
    analyze_tabular_files,
)
from .file_loader import (
    SUPPORTED_EXTENSIONS,
    FileLoadError,
    LoadedFile,
    format_files_for_prompt,
    read_file,
)
from .history import (
    Conversation,
    ConversationStore,
    HistoryError,
    format_local,
    title_from_text,
)
from .ollama_client import (
    ModelInfo,
    OllamaError,
    detect_default_ollama,
    discover_local_models,
    ensure_server,
    is_local_host,
    is_server_up,
    list_models,
    model_available,
    pull_model,
    restart_server,
    stop_local_server,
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

# ----------------------------------------------------------------------
# Palettes de couleurs (thème clair / mode nuit)
# ----------------------------------------------------------------------
PALETTES: dict[str, dict[str, str]] = {
    "light": {
        "BG": "#f3f4f6",
        "CARD": "#ffffff",
        "BORDER": "#e2e8f0",
        "TEXT": "#111827",
        "TEXT_SOFT": "#374151",
        "MUTED": "#6b7280",
        "TITLE": "#0f172a",
        "ACCENT": "#2563eb",
        "ACCENT_DARK": "#1d4ed8",
        "ACCENT_DISABLED": "#93c5fd",
        "OK": "#16a34a",
        "WARN": "#d97706",
        "DANGER": "#dc2626",
        "IDLE": "#94a3b8",
        "SUBTLE": "#f8fafc",
        "SUBTLE_FG": "#64748b",
        "DROP_WARN": "#b45309",
        "INPUT_BORDER": "#d1d5db",
        "INPUT_FOCUS": "#93c5fd",
        "SELECT_BG": "#bfdbfe",
        "SELECT_FG": "#0f172a",
        "GHOST_BG": "#f1f5f9",
        "GHOST_FG": "#1f2937",
        "GHOST_ACTIVE_BG": "#e2e8f0",
        "GHOST_ACTIVE_FG": "#111827",
        "BTN_DISABLED_FG": "#9ca3af",
        "STOP_BG": "#dc2626",
        "STOP_FG": "#ffffff",
        "STOP_DISABLED_BG": "#e5e7eb",
        "STOP_DISABLED_FG": "#9ca3af",
        "STOP_ACTIVE_BG": "#b91c1c",
        "STOP_ACTIVE_FG": "#ffffff",
        "TAG_USER": "#1d4ed8",
        "TAG_ASSISTANT": "#047857",
        "TAG_SYSTEM": "#6b7280",
        "TAG_ERROR": "#b91c1c",
        "TAG_META": "#9ca3af",
        "TREE_ODD": "#f8fafc",
        "PREVIEW_BG": "#f8fafc",
        "COMBO_SELECT_BG": "#e2e8f0",
        "COMBO_SELECT_FG": "#111827",
    },
    "dark": {
        "BG": "#0b1220",
        "CARD": "#111827",
        "BORDER": "#334155",
        "TEXT": "#e5e7eb",
        "TEXT_SOFT": "#cbd5e1",
        "MUTED": "#94a3b8",
        "TITLE": "#f8fafc",
        "ACCENT": "#3b82f6",
        "ACCENT_DARK": "#2563eb",
        "ACCENT_DISABLED": "#1e3a8a",
        "OK": "#22c55e",
        "WARN": "#f59e0b",
        "DANGER": "#f87171",
        "IDLE": "#64748b",
        "SUBTLE": "#162033",
        "SUBTLE_FG": "#94a3b8",
        "DROP_WARN": "#fbbf24",
        "INPUT_BORDER": "#475569",
        "INPUT_FOCUS": "#3b82f6",
        "SELECT_BG": "#1e40af",
        "SELECT_FG": "#f8fafc",
        "GHOST_BG": "#1f2937",
        "GHOST_FG": "#e5e7eb",
        "GHOST_ACTIVE_BG": "#374151",
        "GHOST_ACTIVE_FG": "#f9fafb",
        "BTN_DISABLED_FG": "#64748b",
        "STOP_BG": "#b91c1c",
        "STOP_FG": "#fef2f2",
        "STOP_DISABLED_BG": "#1f2937",
        "STOP_DISABLED_FG": "#64748b",
        "STOP_ACTIVE_BG": "#991b1b",
        "STOP_ACTIVE_FG": "#ffffff",
        "TAG_USER": "#60a5fa",
        "TAG_ASSISTANT": "#34d399",
        "TAG_SYSTEM": "#94a3b8",
        "TAG_ERROR": "#f87171",
        "TAG_META": "#64748b",
        "TREE_ODD": "#172033",
        "PREVIEW_BG": "#0b1220",
        "COMBO_SELECT_BG": "#1e40af",
        "COMBO_SELECT_FG": "#f8fafc",
    },
}

# Valeurs par défaut (thème clair) ; ``apply_palette`` met à jour ces globales.
BG = CARD = BORDER = TEXT = TEXT_SOFT = MUTED = TITLE = ""
ACCENT = ACCENT_DARK = ACCENT_DISABLED = ""
OK = WARN = DANGER = IDLE = ""
SUBTLE = SUBTLE_FG = DROP_WARN = INPUT_BORDER = INPUT_FOCUS = ""
SELECT_BG = SELECT_FG = ""
GHOST_BG = GHOST_FG = GHOST_ACTIVE_BG = GHOST_ACTIVE_FG = BTN_DISABLED_FG = ""
STOP_BG = STOP_FG = STOP_DISABLED_BG = STOP_DISABLED_FG = STOP_ACTIVE_BG = STOP_ACTIVE_FG = ""
TAG_USER = TAG_ASSISTANT = TAG_SYSTEM = TAG_ERROR = TAG_META = ""
TREE_ODD = PREVIEW_BG = COMBO_SELECT_BG = COMBO_SELECT_FG = ""

STATUS_COLORS: dict[str, str] = {}


def apply_palette(name: str) -> str:
    """Active une palette et met à jour les couleurs globales utilisées par l'UI."""

    chosen = name if name in PALETTES else "light"
    globals().update(PALETTES[chosen])
    STATUS_COLORS.update(
        {
            "idle": IDLE,
            "starting": WARN,
            "ready": OK,
            "busy": ACCENT,
            "error": DANGER,
            "info": MUTED,
        }
    )
    return chosen


apply_palette("light")

MODEL_NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:/-]*$")
THINKING_FRAMES = ("⠋", "⠙", "⠹", "⠸", "⠼", "⠴", "⠦", "⠧", "⠇", "⠏")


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
    MAX_DISPLAY_BLOCKS = 4000

    def __init__(self, root: tk.Tk, dnd_enabled: bool) -> None:
        self.root = root
        self.dnd_enabled = bool(dnd_enabled and _HAS_DND)
        self.settings = Settings.load()
        self.settings.theme = apply_palette(self.settings.theme)

        try:
            self.store: ConversationStore | None = ConversationStore()
            self._history_error = ""
        except HistoryError as exc:
            self.store = None
            self._history_error = str(exc)

        self.queue: "queue.Queue[tuple[Any, ...]]" = queue.Queue()
        self.worker: threading.Thread | None = None
        self.cancel_event = threading.Event()
        self.cancel_pull = threading.Event()
        self.server_stop = threading.Event()

        self.busy = False
        self.server_state = "idle"
        self.models: list[ModelInfo] = []
        self.server_models: list[ModelInfo] = []
        self.local_models: list[ModelInfo] = []
        self.files: list[LoadedFile] = []
        self.history: list[dict[str, Any]] = []
        self.display: list[tuple[str, tuple[str, ...]]] = []
        self.current_conversation: Conversation | None = None
        self._refreshing = False
        self._starting = False
        self._stopping = False
        self._pulling = False
        self._loading = False
        self._stats_running = False
        self._model_user_edited = False
        self._pending_file_errors: list[str] = []
        self._status_kind = "info"
        self._thinking = False
        self._thinking_job: str | None = None
        self._thinking_frame = 0

        self._configure_window()
        self._build_fonts()
        self._build_style()
        self._build_ui()
        self._register_dnd()
        self._bind_shortcuts()
        self._load_local_models()
        self._update_file_summary()
        self._update_chat_title()

        self.root.protocol("WM_DELETE_WINDOW", self._on_close)
        self._set_connection("idle", "Vérification d'Ollama…")
        self._log_system(
            f"myIA v{__version__} — assistant local Qwen via Ollama. Aucune donnée ne quitte la machine. "
            "Les conversations sont conservées localement."
        )
        self.root.after(self.POLL_MS, self._poll_queue)
        self.root.after(250, self._startup_check_async)
        self.root.after(700, self._focus_input)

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
        self.font_family = ui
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
        # Liste déroulante du Combobox : sans ces options, elle reste blanche en mode nuit.
        for pattern, value in (
            ("*TCombobox*Listbox.background", SUBTLE),
            ("*TCombobox*Listbox.foreground", TEXT),
            ("*TCombobox*Listbox.selectBackground", SELECT_BG),
            ("*TCombobox*Listbox.selectForeground", SELECT_FG),
        ):
            try:
                self.root.option_add(pattern, value)
            except tk.TclError:
                pass

        themes = style.theme_names()
        wanted = "clam"
        if self.settings.theme == "light" and "vista" in themes:
            wanted = "vista"
        try:
            style.theme_use(wanted)
        except tk.TclError:
            pass

        style.configure(
            "TButton",
            font=(self.font_family, 9),
            padding=(10, 4),
            background=GHOST_BG,
            foreground=GHOST_FG,
            bordercolor=BORDER,
            lightcolor=GHOST_BG,
            darkcolor=GHOST_BG,
            arrowcolor=TEXT,
        )
        style.map(
            "TButton",
            background=[("active", GHOST_ACTIVE_BG), ("pressed", GHOST_ACTIVE_BG)],
            foreground=[("disabled", BTN_DISABLED_FG)],
        )
        style.configure(
            "TCombobox",
            padding=(6, 3),
            fieldbackground=SUBTLE,
            background=GHOST_BG,
            foreground=TEXT,
            arrowcolor=TEXT,
            bordercolor=BORDER,
            selectbackground=COMBO_SELECT_BG,
            selectforeground=COMBO_SELECT_FG,
        )
        style.map(
            "TCombobox",
            fieldbackground=[("readonly", SUBTLE)],
            foreground=[("readonly", TEXT)],
            selectbackground=[("readonly", COMBO_SELECT_BG)],
            selectforeground=[("readonly", COMBO_SELECT_FG)],
        )
        style.configure(
            "Treeview",
            font=(self.font_family, 9),
            rowheight=24,
            background=CARD,
            fieldbackground=CARD,
            foreground=TEXT,
            borderwidth=0,
            bordercolor=BORDER,
            lightcolor=CARD,
            darkcolor=CARD,
        )
        style.map(
            "Treeview",
            background=[("selected", SELECT_BG)],
            foreground=[("selected", SELECT_FG)],
        )
        style.configure(
            "Treeview.Heading",
            font=(self.font_family, 9, "bold"),
            background=GHOST_BG,
            foreground=TEXT,
            bordercolor=BORDER,
            lightcolor=GHOST_BG,
            darkcolor=GHOST_BG,
            relief="flat",
        )
        style.map("Treeview.Heading", background=[("active", GHOST_ACTIVE_BG)])
        style.configure(
            "TScrollbar",
            arrowsize=14,
            background=GHOST_BG,
            troughcolor=BG,
            bordercolor=BORDER,
            arrowcolor=TEXT,
            lightcolor=GHOST_BG,
            darkcolor=GHOST_BG,
        )
        style.map("TScrollbar", background=[("active", GHOST_ACTIVE_BG)])
        style.configure("TPanedwindow", background=BG)
        try:
            style.configure("Sash", background=BORDER, gripcount=0)
        except tk.TclError:
            pass

    def _build_ui(self) -> None:
        header = tk.Frame(self.root, bg=BG)
        header.pack(fill="x", padx=22, pady=(18, 10))
        header.columnconfigure(0, weight=1)

        title_box = tk.Frame(header, bg=BG)
        title_box.grid(row=0, column=0, sticky="w")
        tk.Label(title_box, text="myIA", font=self.title_font, bg=BG, fg=TITLE).pack(anchor="w")
        tk.Label(
            title_box,
            text="Assistant local · Ollama + Qwen · aucune donnée ne quitte la machine",
            font=self.subtitle_font,
            bg=BG,
            fg=MUTED,
        ).pack(anchor="w", pady=(2, 0))

        right_box = tk.Frame(header, bg=BG)
        right_box.grid(row=0, column=1, sticky="e")
        self.theme_btn = self._ghost_button(
            right_box, self._theme_button_text(), self._toggle_theme
        )
        self.theme_btn.pack(side="right", padx=(10, 0))
        self.conn_label = tk.Label(right_box, text="● Arrêté", font=self.ui_bold, bg=BG, fg=IDLE)
        self.conn_label.pack(side="right")

        self._build_toolbar()
        # Les zones fixes (saisie + statut) sont packées avant la zone
        # principale : sinon, sur un écran peu haut, la conversation extensible
        # peut repousser le champ de saisie hors de la fenêtre.
        self._build_status_bar()
        self._build_input_area()
        self._build_main_area()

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

        self.stop_server_btn = self._ghost_button(
            inner, "Arrêter Ollama", self._stop_ollama_async
        )
        self.stop_server_btn.configure(
            fg=DANGER, activeforeground=DANGER, state="disabled"
        )
        self.stop_server_btn.grid(row=0, column=4, padx=(8, 0))

        self.pull_btn = ttk.Button(
            inner, text="Télécharger le modèle", command=self._pull_model_async
        )
        self.pull_btn.grid(row=0, column=5, padx=(8, 0))

        tk.Label(
            inner,
            text=(
                "Modèles détectés automatiquement — choisissez dans la liste "
                "ou saisissez un nom (ex. qwen3.8:27b)."
            ),
            font=self.small_font,
            bg=CARD,
            fg=MUTED,
        ).grid(row=1, column=0, columnspan=6, sticky="w", pady=(7, 0))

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
        self.chat_title_label = tk.Label(
            chat_head,
            text="Nouvelle discussion",
            font=self.small_font,
            bg=CARD,
            fg=MUTED,
        )
        self.chat_title_label.pack(side="left", padx=(8, 0))

        self._ghost_button(chat_head, "Nouvelle discussion", self._clear_conversation).pack(
            side="right", padx=(6, 0)
        )
        self._ghost_button(chat_head, "Copier", self._copy_conversation).pack(side="right")
        self._ghost_button(chat_head, "Historique", self._open_history).pack(
            side="right", padx=(0, 6)
        )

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
            bg=CARD,
            fg=TEXT,
            font=self.ui_font,
            padx=8,
            pady=6,
            spacing1=1,
            spacing3=4,
            selectbackground=SELECT_BG,
            selectforeground=SELECT_FG,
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
            bg=SUBTLE,
            fg=SUBTLE_FG,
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
        self.file_tree.tag_configure("odd", background=TREE_ODD)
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

        self.stats_btn = self._ghost_button(
            files_card,
            "📊 Analyse statistique (CSV / Excel)",
            self._open_statistics,
        )
        self.stats_btn.grid(row=4, column=0, sticky="ew", padx=12, pady=(8, 0))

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
        self.files_hint.grid(row=5, column=0, sticky="ew", padx=14, pady=(8, 12))

    def _build_input_area(self) -> None:
        input_card = tk.Frame(self.root, bg=CARD, highlightbackground=BORDER, highlightthickness=1)
        input_card.pack(side="bottom", fill="x", padx=22, pady=(10, 8))
        input_card.columnconfigure(0, weight=1)

        top = tk.Frame(input_card, bg=CARD)
        top.grid(row=0, column=0, columnspan=2, sticky="ew", padx=14, pady=(8, 4))
        tk.Label(top, text="Votre message", font=self.small_bold, bg=CARD, fg=TEXT_SOFT).pack(
            side="left"
        )
        tk.Label(
            top,
            text="Ctrl+Entrée envoyer · Échap/Arrêter interrompre · Ctrl+N nouvelle discussion · Ctrl+H historique · Ctrl+D thème",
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
            highlightbackground=INPUT_BORDER,
            highlightcolor=INPUT_FOCUS,
            bg=CARD,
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
            text="Arrêter",
            command=self._stop_generation,
            state="disabled",
            bg=STOP_DISABLED_BG,
            fg=STOP_DISABLED_FG,
            disabledforeground=STOP_DISABLED_FG,
            activebackground=STOP_ACTIVE_BG,
            activeforeground=STOP_ACTIVE_FG,
            relief="flat",
            bd=0,
            padx=14,
            pady=6,
            font=self.ui_bold,
            cursor="arrow",
        )
        self.stop_btn.pack(fill="x", pady=(6, 0))
        self._set_send_enabled(True)

    def _build_status_bar(self) -> None:
        status = tk.Frame(self.root, bg=BG)
        status.pack(side="bottom", fill="x", padx=24, pady=(0, 10))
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
            "role_user", font=self.ui_bold, foreground=TAG_USER, spacing1=12, spacing3=3
        )
        self.chat.tag_configure(
            "role_assistant", font=self.ui_bold, foreground=TAG_ASSISTANT, spacing1=12, spacing3=3
        )
        self.chat.tag_configure(
            "role_system", font=self.small_font, foreground=TAG_SYSTEM, spacing1=6, spacing3=2
        )
        self.chat.tag_configure(
            "role_error", font=self.ui_bold, foreground=TAG_ERROR, spacing1=12, spacing3=2
        )
        self.chat.tag_configure("role_error_body", font=self.ui_font, foreground=TAG_ERROR)
        self.chat.tag_configure("body", font=self.ui_font, foreground=TEXT)
        self.chat.tag_configure("meta", font=self.small_font, foreground=TAG_META, spacing1=6)
        self.chat.tag_configure(
            "thinking",
            font=self.mono_font,
            foreground=ACCENT,
            spacing1=6,
            spacing3=2,
        )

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
            bg=GHOST_BG,
            fg=GHOST_FG,
            activebackground=GHOST_ACTIVE_BG,
            activeforeground=GHOST_ACTIVE_FG,
            disabledforeground=BTN_DISABLED_FG,
            relief="flat",
            bd=0,
            padx=12,
            pady=5,
            font=self.ui_font,
            cursor="hand2",
        )

    # ------------------------------------------------------------------
    # Thème clair / mode nuit
    # ------------------------------------------------------------------
    def _theme_button_text(self) -> str:
        return "☀ Mode clair" if self.settings.theme == "dark" else "🌙 Mode nuit"

    def _toggle_theme(self) -> None:
        if self.busy or self._starting or self._pulling or self._stats_running:
            self._set_status("Attendez la fin de l'opération en cours avant de changer de thème.", "starting")
            return
        self.settings.theme = "dark" if self.settings.theme == "light" else "light"
        self.settings.save()
        self._rebuild_ui_for_theme()
        self._set_status(
            "Mode nuit activé." if self.settings.theme == "dark" else "Mode clair activé.",
            "info",
        )

    def _rebuild_ui_for_theme(self) -> None:
        """Recrée l'interface avec la nouvelle palette en conservant l'état."""

        model = self.model_var.get() if hasattr(self, "model_var") else self.settings.model
        model_values = [item.name for item in self.models]
        input_content = self.input_text.get("1.0", "end-1c") if hasattr(self, "input_text") else ""
        transcript = list(self.display)
        status_text = self.status_label.cget("text") if hasattr(self, "status_label") else "Prêt."
        status_kind = self._status_kind
        server_state = self.server_state

        for child in list(self.root.winfo_children()):
            child.destroy()

        apply_palette(self.settings.theme)
        self.root.configure(bg=BG)
        self._build_style()
        self._build_ui()
        self._register_dnd()
        self._bind_shortcuts()

        self.model_var.set(model)
        self.model_combo.configure(values=model_values)
        self._set_connection(server_state)
        self._set_status(status_text, status_kind)
        self.input_text.insert("1.0", input_content)
        self.display = transcript
        self._render_transcript()
        self._refresh_file_tree()
        self._update_file_summary()
        self._update_chat_title()
        self._set_send_enabled(not self.busy)
        self._set_stop_enabled(self.busy)
        self.root.after(80, self._focus_input)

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
            color = SUBTLE_FG
        else:
            text = "Glisser-déposer indisponible\nCliquez pour parcourir un fichier"
            color = DROP_WARN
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
        self._ghost_button(header, "Fermer", window.destroy).pack(side="right")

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
            bg=PREVIEW_BG,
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

    def _tabular_paths(self) -> list[Path]:
        """Chemins des pièces jointes exploitables par l'analyse statistique."""

        return [
            item.path
            for item in self.files
            if item.path.suffix.lower() in TABULAR_EXTENSIONS
        ]

    def _open_statistics(self) -> None:
        """Lance l'analyse pandas/NumPy des fichiers tabulaires joints."""

        if self._stats_running:
            self._set_status("Une analyse statistique est déjà en cours…", "starting")
            return
        if self._loading:
            self._set_status("Attendez la fin de la lecture des fichiers.", "starting")
            return
        paths = self._tabular_paths()
        if not paths:
            messagebox.showinfo(
                "Analyse statistique",
                "Ajoutez d'abord au moins un fichier CSV, TSV, XLSX ou XLSM, "
                "puis cliquez de nouveau sur « Analyse statistique ».",
                parent=self.root,
            )
            return

        self._stats_running = True
        self.stats_btn.configure(state="disabled")
        self._set_status(
            f"Analyse statistique de {len(paths)} fichier(s) avec pandas et NumPy…",
            "starting",
        )
        snapshot = list(paths)

        def work() -> None:
            try:
                report = analyze_tabular_files(snapshot)
                self.queue.put(("stats_done", report))
            except StatsError as exc:
                self.queue.put(("stats_error", str(exc)))
            except Exception as exc:  # noqa: BLE001
                self.queue.put(("stats_error", f"Erreur inattendue : {exc}"))

        threading.Thread(target=work, daemon=True).start()

    def _finish_statistics(self, report: StatsReport | None, error: str = "") -> None:
        self._stats_running = False
        self.stats_btn.configure(state="normal")
        if report is not None:
            detail = f"{report.file_count} fichier(s)"
            if report.sheet_count != report.file_count:
                detail += f", {report.sheet_count} feuille(s)"
            self._set_status(f"Analyse statistique terminée — {detail}.", "ready")
            self._show_statistics_dialog(report)
            return
        self._set_status("Analyse statistique impossible.", "error")
        messagebox.showerror("Analyse statistique", error, parent=self.root)

    def _show_statistics_dialog(self, report: StatsReport) -> None:
        dialog = tk.Toplevel(self.root)
        dialog.title("Analyse statistique — myIA")
        dialog.geometry("980x680")
        dialog.minsize(720, 460)
        dialog.configure(bg=CARD)
        dialog.transient(self.root)
        dialog.grab_set()

        header = tk.Frame(dialog, bg=CARD)
        header.pack(fill="x", padx=18, pady=(14, 4))
        tk.Label(
            header,
            text="Statistiques descriptives",
            font=self.section_font,
            bg=CARD,
            fg=TEXT,
            anchor="w",
        ).pack(side="left")
        self._ghost_button(header, "Fermer", dialog.destroy).pack(side="right")

        tk.Label(
            dialog,
            text=(
                "Calcul local avec pandas + NumPy · aucune donnée envoyée. "
                "Copiez le rapport ou insérez-le dans votre message."
            ),
            font=self.small_font,
            bg=CARD,
            fg=MUTED,
            anchor="w",
        ).pack(fill="x", padx=18, pady=(0, 8))

        body = tk.Frame(dialog, bg=CARD)
        body.pack(fill="both", expand=True, padx=14, pady=(0, 8))
        body.rowconfigure(0, weight=1)
        body.columnconfigure(0, weight=1)

        viewer = tk.Text(
            body,
            wrap="word",
            font=self.mono_font,
            bg=PREVIEW_BG,
            fg=TEXT,
            relief="flat",
            padx=10,
            pady=8,
            selectbackground=SELECT_BG,
            selectforeground=SELECT_FG,
        )
        viewer.grid(row=0, column=0, sticky="nsew")
        scroll = ttk.Scrollbar(body, orient="vertical", command=viewer.yview)
        scroll.grid(row=0, column=1, sticky="ns")
        viewer.configure(yscrollcommand=scroll.set)
        viewer.insert("1.0", report.text)
        viewer.configure(state="disabled")

        def copy_report() -> None:
            self.root.clipboard_clear()
            self.root.clipboard_append(report.text)
            self.root.update_idletasks()
            self._set_status("Rapport statistique copié dans le presse-papiers.", "ready")

        def insert_report() -> None:
            self._insert_statistics_report(report.text)
            try:
                dialog.grab_release()
            except tk.TclError:
                pass
            dialog.destroy()

        actions = tk.Frame(dialog, bg=CARD)
        actions.pack(fill="x", padx=16, pady=(0, 14))
        self._accent_button(actions, "Insérer dans le message", insert_report).pack(
            side="left"
        )
        self._ghost_button(actions, "Copier", copy_report).pack(side="left", padx=(8, 0))
        self._ghost_button(actions, "Fermer", dialog.destroy).pack(side="right")

        dialog.bind("<Escape>", lambda _event: dialog.destroy())
        dialog.update_idletasks()
        width = max(820, min(1100, dialog.winfo_reqwidth()))
        height = max(520, min(820, dialog.winfo_reqheight()))
        screen_w = dialog.winfo_screenwidth()
        screen_h = dialog.winfo_screenheight()
        dialog.geometry(
            f"{width}x{height}+{max(0, (screen_w - width) // 2)}"
            f"+{max(0, (screen_h - height) // 3)}"
        )
        viewer.focus_set()

    def _insert_statistics_report(self, text: str) -> None:
        if not hasattr(self, "input_text"):
            return
        current = self.input_text.get("1.0", "end-1c")
        prefix = "\n\n" if current.strip() else ""
        self.input_text.insert("end", prefix + text.strip() + "\n")
        self._set_status("Rapport statistique inséré dans le message.", "ready")
        self.root.after(80, self._focus_input)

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
        can_stop = (
            state == "ready"
            and is_local_host(self.settings.host)
            and not self._starting
            and not self._stopping
        )
        if hasattr(self, "stop_server_btn"):
            self.stop_server_btn.configure(
                state="normal" if can_stop else "disabled",
                cursor="hand2" if can_stop else "arrow",
            )
        if detail:
            self._set_status(detail, state)

    def _set_status(self, text: str, kind: str = "info") -> None:
        color = STATUS_COLORS.get(kind, MUTED)
        one_line = " ".join(str(text).split())
        if len(one_line) > 170:
            one_line = one_line[:167] + "…"
        self._status_kind = kind
        try:
            self.status_label.configure(text=one_line or "Prêt.", fg=color)
        except tk.TclError:
            pass

    def _focus_input(self) -> None:
        """Place le curseur dans la zone de saisie dès que la fenêtre est prête."""

        try:
            if self.input_text.winfo_exists() and self.input_text.winfo_ismapped():
                self.input_text.focus_set()
        except tk.TclError:
            pass

    def _load_local_models(self) -> None:
        """Remplit la liste déroulante depuis les manifestes Ollama locaux.

        La détection fonctionne même si le serveur est arrêté : l'utilisateur
        voit immédiatement les modèles déjà téléchargés.
        """

        try:
            self.local_models = discover_local_models()
        except Exception:  # noqa: BLE001 - la détection ne doit jamais bloquer l'app
            self.local_models = []
        self._refresh_model_choices()

    @staticmethod
    def _merge_models(*groups: Sequence[ModelInfo]) -> list[ModelInfo]:
        merged: dict[str, ModelInfo] = {}
        for group in groups:
            for model in group or []:
                key = model.name.strip().lower()
                if key and key not in merged:
                    merged[key] = model
        return sorted(merged.values(), key=lambda item: item.name.lower())

    def _refresh_model_choices(self) -> list[str]:
        self.models = self._merge_models(self.server_models, self.local_models)
        names = [model.name for model in self.models]
        self.model_combo.configure(values=names)
        current = self.model_var.get().strip()
        if names and (not current or not model_available(names, current)):
            if not self._model_user_edited:
                pick = self._preferred_model(names)
                self.model_var.set(pick)
                if pick != self.settings.model:
                    self.settings.model = pick
                    self.settings.save()
        return names

    def _startup_check_async(self) -> None:
        """Au démarrage : détecte les modèles locaux et une instance Ollama."""

        if self._refreshing:
            return
        self._refreshing = True
        self.refresh_btn.configure(state="disabled")
        host = self.settings.host

        def work() -> None:
            try:
                local = discover_local_models()
                self.queue.put(("local_models", local))
                if not is_server_up(host):
                    alternate = detect_default_ollama(host)
                    if alternate:
                        models = list_models(alternate)
                        self.queue.put(("host_autodetected", alternate, models))
                        return
                    self.queue.put(("startup_idle",))
                    return
                models = list_models(host)
                self.queue.put(("startup_running", models))
            except OllamaError as exc:
                self.queue.put(("models", [], str(exc)))
                self.queue.put(("connection", "error", None))
            except Exception as exc:  # noqa: BLE001
                self.queue.put(("models", [], f"Erreur inattendue : {exc}"))
                self.queue.put(("connection", "error", None))
            finally:
                self.queue.put(("refresh_done",))

        threading.Thread(target=work, daemon=True).start()

    def _refresh_models_async(self) -> None:
        if self._refreshing:
            return
        self._refreshing = True
        self.refresh_btn.configure(state="disabled")
        host = self.settings.host

        def work() -> None:
            try:
                local = discover_local_models()
                self.queue.put(("local_models", local))
                if not is_server_up(host):
                    alternate = detect_default_ollama(host)
                    if alternate:
                        models = list_models(alternate)
                        self.queue.put(("host_autodetected", alternate, models))
                        return
                    count = len(local)
                    detail = (
                        f"Arrêté — {count} modèle(s) local(aux) détecté(s). "
                        "Cliquez sur « Démarrer Qwen / Ollama »."
                        if count
                        else "Arrêté — cliquez sur « Démarrer Qwen / Ollama »."
                    )
                    self.queue.put(("connection", "idle", detail))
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

    def _handle_existing_server(self, models: list[ModelInfo]) -> None:
        """Applique la politique choisie face à une instance déjà active."""

        policy = self.settings.startup_policy
        if policy not in {"ask", "use", "restart"}:
            policy = "ask"
        if policy == "restart" and not is_local_host(self.settings.host):
            self._log_system(
                "Redémarrage demandé mais le serveur Ollama est distant : connexion directe."
            )
            policy = "use"

        if policy == "restart":
            self._log_system(
                "Instance Ollama déjà active : redémarrage automatique demandé dans les préférences."
            )
            self._restart_ollama_async()
            return

        if policy == "ask":
            choice = self._ask_existing_server(models)
            if choice == "restart":
                self._log_system(
                    "Instance Ollama déjà active : arrêt puis redémarrage pour repartir d'un état propre."
                )
                self._restart_ollama_async()
                return
            if self.settings.startup_policy == "ask":
                self._log_system(
                    "Instance Ollama déjà active : myIA s'y connecte sans redémarrage."
                )
        else:
            self._log_system(
                "Instance Ollama déjà active : connexion directe (préférence enregistrée)."
            )

        self._apply_models(models, "")
        self._set_connection("ready")
        if models:
            self._set_status(
                f"Ollama était déjà démarré — {len(models)} modèle(s) disponible(s).",
                "ready",
            )
        else:
            self._set_status(
                "Ollama est actif mais aucun modèle n'est installé. "
                "Utilisez « Télécharger le modèle ».",
                "error",
            )
        self.root.after(120, self._focus_input)

    def _ask_existing_server(self, models: list[ModelInfo]) -> str:
        """Demande à l'utilisateur s'il faut réutiliser ou relancer l'instance."""

        result = {"choice": "use"}
        local = is_local_host(self.settings.host)

        dialog = tk.Toplevel(self.root)
        dialog.title("Ollama déjà démarré")
        dialog.configure(bg=CARD)
        dialog.resizable(False, False)
        dialog.transient(self.root)
        dialog.grab_set()

        wrap = tk.Frame(dialog, bg=CARD)
        wrap.pack(fill="both", expand=True, padx=22, pady=18)
        wrap.columnconfigure(0, weight=1)

        tk.Label(
            wrap,
            text="Une instance d'Ollama est déjà active",
            font=self.section_font,
            bg=CARD,
            fg=TEXT,
            anchor="w",
        ).grid(row=0, column=0, sticky="ew")

        tk.Label(
            wrap,
            text=f"{self.settings.host}  ·  {len(models)} modèle(s) installé(s)",
            font=self.small_bold,
            bg=CARD,
            fg=ACCENT if self.settings.theme == "light" else TAG_USER,
            anchor="w",
        ).grid(row=1, column=0, sticky="ew", pady=(4, 10))

        names = "\n".join(f"•  {item.name}" for item in models[:7])
        if len(models) > 7:
            names += f"\n•  … et {len(models) - 7} autre(s)"
        if not names:
            names = "•  Aucun modèle installé"

        tk.Label(
            wrap,
            text=names,
            font=self.small_font,
            bg=SUBTLE,
            fg=TEXT_SOFT,
            justify="left",
            anchor="w",
            padx=12,
            pady=8,
            relief="flat",
        ).grid(row=2, column=0, sticky="ew")

        explanation = (
            "myIA peut utiliser directement cette instance, sans rien interrompre. "
            "Vous pouvez aussi l'arrêter et la relancer : les modèles chargés en mémoire "
            "seront déchargés, puis le serveur redémarrera proprement."
        )
        if not local:
            explanation += (
                "\n\nLe serveur configuré est distant : l'arrêt/relance automatique "
                "n'est disponible que pour une instance locale."
            )

        tk.Label(
            wrap,
            text=explanation,
            font=self.small_font,
            bg=CARD,
            fg=MUTED,
            justify="left",
            anchor="w",
            wraplength=520,
        ).grid(row=3, column=0, sticky="ew", pady=(12, 10))

        remember = tk.BooleanVar(value=False)
        check = tk.Checkbutton(
            wrap,
            text="Se souvenir de ce choix pour les prochains démarrages",
            variable=remember,
            font=self.small_font,
            bg=CARD,
            fg=TEXT_SOFT,
            activebackground=CARD,
            activeforeground=TEXT,
            selectcolor=SUBTLE,
            anchor="w",
            highlightthickness=0,
            bd=0,
            cursor="hand2",
        )
        check.grid(row=4, column=0, sticky="w", pady=(0, 14))

        buttons = tk.Frame(wrap, bg=CARD)
        buttons.grid(row=5, column=0, sticky="e")

        def choose(choice: str) -> None:
            result["choice"] = choice
            if remember.get():
                self.settings.startup_policy = choice
                self.settings.save()
            try:
                dialog.grab_release()
            except tk.TclError:
                pass
            dialog.destroy()

        use_btn = self._accent_button(
            buttons, "Utiliser l'instance existante", lambda: choose("use")
        )
        use_btn.pack(side="left")

        restart_btn = self._ghost_button(buttons, "Arrêter et relancer", lambda: choose("restart"))
        restart_btn.configure(fg=DANGER, activeforeground=DANGER, disabledforeground=BTN_DISABLED_FG)
        restart_btn.pack(side="left", padx=(8, 0))
        if not local:
            restart_btn.configure(state="disabled")

        dialog.protocol("WM_DELETE_WINDOW", lambda: choose("use"))
        dialog.update_idletasks()
        width = max(600, dialog.winfo_reqwidth())
        height = dialog.winfo_reqheight()
        screen_w = dialog.winfo_screenwidth()
        screen_h = dialog.winfo_screenheight()
        dialog.geometry(
            f"{width}x{height}+{max(0, (screen_w - width) // 2)}+{max(0, (screen_h - height) // 3)}"
        )
        dialog.wait_window()
        return result["choice"]

    def _start_ollama_async(self) -> None:
        if self._starting:
            return
        self._starting = True
        self.start_btn.configure(state="disabled")
        self._set_connection("starting", "Démarrage en cours…")
        host = self.settings.host

        def work() -> None:
            try:
                alternate = detect_default_ollama(host)
                if alternate:
                    models = list_models(alternate)
                    self.queue.put(("host_autodetected", alternate, models))
                    return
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

    def _restart_ollama_async(self) -> None:
        if self._starting:
            return
        if not is_local_host(self.settings.host):
            self._set_status(
                "L'arrêt/relance automatique n'est disponible que pour Ollama en local.",
                "error",
            )
            return
        self._starting = True
        self.start_btn.configure(state="disabled")
        self._set_connection("starting", "Arrêt puis redémarrage d'Ollama…")
        host = self.settings.host

        def work() -> None:
            try:
                restart_server(
                    host,
                    lambda text: self.queue.put(("status", text)),
                    self.server_stop,
                    timeout=60.0,
                )
                models = list_models(host)
                self.queue.put(("start_done", True, "Instance Ollama redémarrée."))
                self.queue.put(("models", models, ""))
                self.queue.put(("connection", "ready", None))
            except OllamaError as exc:
                self.queue.put(("start_done", False, str(exc)))
                self.queue.put(("connection", "error", None))
            except Exception as exc:  # noqa: BLE001
                self.queue.put(("start_done", False, f"Erreur inattendue : {exc}"))
                self.queue.put(("connection", "error", None))

        threading.Thread(target=work, daemon=True).start()

    def _stop_ollama_async(self) -> None:
        """Arrête l'instance Ollama locale sans fermer myIA."""

        if self._starting or self._stopping:
            return
        if self.busy:
            self._set_status(
                "Arrêtez la génération en cours avant d'arrêter Ollama.", "starting"
            )
            return
        host = self.settings.host
        if not is_local_host(host):
            self._set_status(
                "L'arrêt d'Ollama n'est disponible que pour une instance locale.",
                "error",
            )
            return
        if self.server_state != "ready":
            self._set_status("Ollama n'est pas démarré.", "idle")
            return
        if not messagebox.askyesno(
            "Arrêter Ollama",
            "Arrêter le serveur Ollama local ?\n\n"
            "Les discussions sont enregistrées localement et restent accessibles. "
            "Vous pourrez redémarrer Ollama avec « Démarrer Qwen / Ollama ».",
            parent=self.root,
        ):
            return

        self._stopping = True
        self.start_btn.configure(state="disabled")
        self.stop_server_btn.configure(state="disabled", cursor="arrow")
        self._set_connection("starting", "Arrêt d'Ollama en cours…")

        def work() -> None:
            try:
                pids = stop_local_server(
                    host, lambda text: self.queue.put(("status", text))
                )
                self.queue.put(("server_stopped", pids))
            except OllamaError as exc:
                self.queue.put(("server_stop_error", str(exc)))
            except Exception as exc:  # noqa: BLE001
                self.queue.put(("server_stop_error", f"Erreur inattendue : {exc}"))

        threading.Thread(target=work, daemon=True).start()

    def _apply_models(self, models: list[ModelInfo], error: str) -> None:
        self.server_models = list(models or [])
        names = self._refresh_model_choices()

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
        if self.current_conversation is not None:
            self.current_conversation.model = name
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
    # Transcription de la conversation
    # ------------------------------------------------------------------
    def _remember(self, text: str, *tags: str) -> None:
        self.display.append((text, tuple(tags)))
        if len(self.display) > self.MAX_DISPLAY_BLOCKS:
            del self.display[: len(self.display) - self.MAX_DISPLAY_BLOCKS]

    def _append_chat(self, text: str, *tags: str) -> None:
        self._remember(text, *tags)
        self._insert_chat(text, tags)

    def _insert_chat(self, text: str, tags: Sequence[str]) -> None:
        self.chat.configure(state="normal")
        self.chat.insert("end", text, tuple(tags))
        self.chat.configure(state="disabled")
        self.chat.see("end")

    def _append_chunk(self, text: str) -> None:
        if text and self._thinking:
            self._stop_thinking(remove=True)
            if self.cancel_event.is_set():
                self._set_status("Arrêt demandé…", "starting")
            else:
                self._set_status("Réponse en cours…", "busy")
        at_bottom = self.chat.yview()[1] >= 0.995
        self.chat.configure(state="normal")
        self.chat.insert("end", text, ("body",))
        self.chat.configure(state="disabled")
        if at_bottom:
            self.chat.see("end")

    def _render_transcript(self) -> None:
        self.chat.configure(state="normal")
        self.chat.delete("1.0", "end")
        for text, tags in self.display:
            self.chat.insert("end", text, tags)
        self.chat.configure(state="disabled")
        self.chat.see("end")

    # ------------------------------------------------------------------
    # Animation « Qwen réfléchit »
    # ------------------------------------------------------------------
    def _thinking_text(self) -> str:
        frame = THINKING_FRAMES[self._thinking_frame % len(THINKING_FRAMES)]
        dots = "." * (1 + self._thinking_frame % 3)
        return f"{frame} Qwen réfléchit{dots} · bouton Arrêter (Échap) pour interrompre\n"

    def _start_thinking(self) -> None:
        """Affiche une ligne animée dans la conversation pendant l'attente."""

        self._stop_thinking(remove=True)
        self._thinking = True
        self._thinking_frame = 0
        try:
            self.chat.configure(state="normal")
            self.chat.insert("end", self._thinking_text(), ("thinking",))
            self.chat.configure(state="disabled")
            self.chat.see("end")
        except tk.TclError:
            self._thinking = False
            return
        try:
            self._thinking_job = self.root.after(130, self._animate_thinking)
        except tk.TclError:
            self._thinking_job = None

    def _replace_thinking_text(self, text: str) -> None:
        try:
            ranges = self.chat.tag_ranges("thinking")
            self.chat.configure(state="normal")
            if ranges:
                self.chat.delete(ranges[0], ranges[1])
            self.chat.insert("end", text, ("thinking",))
            self.chat.configure(state="disabled")
            self.chat.see("end")
        except tk.TclError:
            self._thinking = False

    def _animate_thinking(self) -> None:
        self._thinking_job = None
        if not self._thinking:
            return
        self._thinking_frame += 1
        self._replace_thinking_text(self._thinking_text())
        if not self._thinking:
            return
        try:
            self._thinking_job = self.root.after(130, self._animate_thinking)
        except tk.TclError:
            self._thinking_job = None

    def _stop_thinking(self, remove: bool = True) -> None:
        self._thinking = False
        if self._thinking_job is not None:
            try:
                self.root.after_cancel(self._thinking_job)
            except tk.TclError:
                pass
            self._thinking_job = None
        if not remove:
            return
        try:
            ranges = self.chat.tag_ranges("thinking")
            if ranges:
                self.chat.configure(state="normal")
                self.chat.delete(ranges[0], ranges[1])
                self.chat.configure(state="disabled")
        except tk.TclError:
            pass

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
        """Démarre une nouvelle discussion sans supprimer l'historique local."""

        if self.busy:
            self._set_status("Arrêtez la génération avant de créer une nouvelle discussion.", "starting")
            return
        if self.history and not messagebox.askyesno(
            "Nouvelle discussion",
            "Démarrer une nouvelle discussion ?\n\n"
            "La discussion actuelle reste enregistrée localement dans l'historique "
            "et pourra être rouverte tant que vous ne la supprimez pas.",
            parent=self.root,
        ):
            return
        if self.history:
            self._save_current_conversation(silent=True)
        self.chat.configure(state="normal")
        self.chat.delete("1.0", "end")
        self.chat.configure(state="disabled")
        self.display.clear()
        self.history.clear()
        self.current_conversation = None
        self._update_chat_title()
        self._log_system(
            "Nouvelle discussion. Les discussions précédentes restent dans l'historique local "
            "(%APPDATA%\\myIA\\conversations) jusqu'à suppression manuelle."
        )
        self._set_status("Nouvelle discussion prête. L'historique local est conservé.", "idle")
        self.root.after(80, self._focus_input)

    def _set_send_enabled(self, enabled: bool) -> None:
        self.send_btn.configure(
            state="normal" if enabled else "disabled",
            bg=ACCENT if enabled else ACCENT_DISABLED,
            cursor="hand2" if enabled else "arrow",
        )

    def _set_stop_enabled(self, enabled: bool) -> None:
        """Active/désactive le bouton « Arrêter » avec un rendu clairement visible."""

        self.stop_btn.configure(
            state="normal" if enabled else "disabled",
            bg=STOP_BG if enabled else STOP_DISABLED_BG,
            fg=STOP_FG if enabled else STOP_DISABLED_FG,
            cursor="hand2" if enabled else "arrow",
        )

    def _send_message(self, _event=None) -> str:
        if self.busy:
            self._set_status("Génération en cours… utilisez « Arrêter » (Échap).", "starting")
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
            selected.append(
                {"role": str(entry.get("role", "user")), "content": content}
            )
            used += len(content)
        selected.reverse()
        return selected

    def _start_generation(self, user_text: str, model: str) -> None:
        self.busy = True
        self._set_send_enabled(False)
        self._set_stop_enabled(True)
        self.cancel_event = threading.Event()
        self._set_status(f"Qwen réfléchit — {model}…", "busy")

        if self.current_conversation is None:
            self.current_conversation = Conversation.new(model)
        self.current_conversation.model = model
        if (
            not self.current_conversation.messages
            or self.current_conversation.title in {"", "Nouvelle conversation", "Nouvelle discussion"}
        ):
            self.current_conversation.title = title_from_text(user_text)
        self._update_chat_title()

        stamp = time.strftime("%H:%M")
        self.history.append({"role": "user", "content": user_text, "time": stamp})
        self._append_chat(f"Vous · {stamp}\n", "role_user")
        self._append_chat(user_text + "\n", "body")
        self._append_chat(f"Qwen · {stamp}\n", "role_assistant")
        self._start_thinking()
        self._save_current_conversation(silent=True)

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
        self._set_stop_enabled(False)

    def _finish_generation(
        self,
        full_text: str,
        elapsed: float | None,
        cancelled: bool = False,
        error: str | None = None,
    ) -> None:
        self.busy = False
        self._stop_thinking(remove=True)
        self._set_send_enabled(True)
        self._set_stop_enabled(False)

        if full_text.strip():
            self._remember(full_text.rstrip() + "\n", "body")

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
                self.history.append(
                    {
                        "role": "assistant",
                        "content": full_text.strip(),
                        "time": time.strftime("%H:%M"),
                    }
                )
            self._set_status("Erreur de génération — voir la conversation.", "error")
        elif cancelled:
            if full_text.strip():
                self.history.append(
                    {
                        "role": "assistant",
                        "content": full_text.strip(),
                        "time": time.strftime("%H:%M"),
                        "elapsed": elapsed or 0.0,
                    }
                )
            self._set_status("Génération interrompue.", "idle")
        else:
            assistant_text = full_text.strip()
            if assistant_text:
                self.history.append(
                    {
                        "role": "assistant",
                        "content": assistant_text,
                        "time": time.strftime("%H:%M"),
                        "elapsed": elapsed or 0.0,
                    }
                )
            else:
                self._append_chat("\n(Le modèle n'a renvoyé aucun texte.)\n", "role_error_body")
            self._set_status("Réponse terminée.", "ready")

        self._save_current_conversation(silent=True)
        self.input_text.focus_set()

    # ------------------------------------------------------------------
    # Historique local
    # ------------------------------------------------------------------
    def _file_to_dict(self, item: LoadedFile) -> dict[str, Any]:
        return {
            "path": str(item.path),
            "name": item.name,
            "size": int(item.size),
            "kind": item.kind,
            "text": item.text,
            "truncated": bool(item.truncated),
            "note": item.note,
        }

    def _file_from_dict(self, raw: dict[str, Any]) -> LoadedFile:
        path_text = str(raw.get("path") or raw.get("name") or "fichier")
        return LoadedFile(
            path=Path(path_text),
            name=str(raw.get("name") or Path(path_text).name or "fichier"),
            size=int(raw.get("size") or 0),
            kind=str(raw.get("kind") or ""),
            text=str(raw.get("text") or ""),
            truncated=bool(raw.get("truncated")),
            note=str(raw.get("note") or ""),
        )

    def _update_chat_title(self) -> None:
        if not hasattr(self, "chat_title_label"):
            return
        if self.current_conversation is None:
            title = "Nouvelle discussion"
        else:
            title = self.current_conversation.title or "Sans titre"
        if len(title) > 46:
            title = title[:45].rstrip() + "…"
        self.chat_title_label.configure(text=title)

    def _save_current_conversation(self, silent: bool = False) -> None:
        if self.store is None or not self.history:
            return
        conversation = self.current_conversation
        model = self.model_var.get().strip() if hasattr(self, "model_var") else self.settings.model
        if conversation is None:
            conversation = Conversation.new(model)
            self.current_conversation = conversation
        first_user = next(
            (
                message.get("content", "")
                for message in self.history
                if message.get("role") == "user"
            ),
            "",
        )
        if conversation.title in {"", "Nouvelle conversation", "Nouvelle discussion"} and first_user:
            conversation.title = title_from_text(first_user)
        conversation.model = model or conversation.model
        conversation.messages = [dict(message) for message in self.history]
        conversation.files = [self._file_to_dict(item) for item in self.files]
        conversation.touch()
        try:
            self.store.save(conversation)
        except HistoryError as exc:
            if not silent:
                self._set_status(str(exc), "error")
            return
        self._update_chat_title()

    def _open_history(self) -> None:
        if self.busy:
            self._set_status("Arrêtez la génération avant d'ouvrir l'historique.", "starting")
            return
        if self.store is None:
            messagebox.showerror(
                "Historique indisponible",
                self._history_error or "Le dossier d'historique n'est pas accessible.",
                parent=self.root,
            )
            return

        dialog = tk.Toplevel(self.root)
        dialog.title("Historique des conversations")
        dialog.geometry("820x500")
        dialog.configure(bg=CARD)
        dialog.transient(self.root)
        dialog.minsize(680, 380)

        header = tk.Frame(dialog, bg=CARD)
        header.pack(fill="x", padx=18, pady=(14, 8))
        tk.Label(
            header,
            text="Historique local",
            font=self.section_font,
            bg=CARD,
            fg=TEXT,
            anchor="w",
        ).pack(side="left")
        self._ghost_button(header, "Fermer", dialog.destroy).pack(side="right")

        subtitle = tk.Label(
            dialog,
            text="Conversations enregistrées dans %APPDATA%\\myIA\\conversations",
            font=self.small_font,
            bg=CARD,
            fg=MUTED,
            anchor="w",
        )
        subtitle.pack(fill="x", padx=18, pady=(0, 8))

        body = tk.Frame(dialog, bg=CARD)
        body.pack(fill="both", expand=True, padx=16, pady=(0, 8))
        body.rowconfigure(0, weight=1)
        body.columnconfigure(0, weight=1)

        tree = ttk.Treeview(
            body,
            columns=("title", "model", "updated", "count"),
            show="headings",
            selectmode="browse",
        )
        tree.heading("title", text="Titre")
        tree.heading("model", text="Modèle")
        tree.heading("updated", text="Dernière activité")
        tree.heading("count", text="Messages")
        tree.column("title", width=360, minwidth=200, stretch=True)
        tree.column("model", width=150, minwidth=100, stretch=False)
        tree.column("updated", width=150, minwidth=120, stretch=False, anchor="center")
        tree.column("count", width=80, minwidth=60, stretch=False, anchor="center")
        tree.grid(row=0, column=0, sticky="nsew")
        scroll = ttk.Scrollbar(body, orient="vertical", command=tree.yview)
        scroll.grid(row=0, column=1, sticky="ns")
        tree.configure(yscrollcommand=scroll.set)

        empty = tk.Label(
            body,
            text="Aucune conversation enregistrée pour le moment.\n"
            "Vos échanges seront ajoutés automatiquement.",
            font=self.small_font,
            bg=CARD,
            fg=MUTED,
            justify="center",
        )

        known: dict[str, Conversation] = {}

        def refresh() -> None:
            known.clear()
            for row in tree.get_children():
                tree.delete(row)
            assert self.store is not None
            for conversation in self.store.list():
                known[conversation.id] = conversation
                tree.insert(
                    "",
                    "end",
                    iid=conversation.id,
                    values=(
                        conversation.title,
                        conversation.model or "—",
                        format_local(conversation.updated_at),
                        conversation.message_count,
                    ),
                )
            if known:
                empty.place_forget()
                children = tree.get_children()
                if children:
                    tree.selection_set(children[0])
            else:
                empty.place(relx=0.5, rely=0.5, anchor="center")

        def selected() -> Conversation | None:
            selection = tree.selection()
            if not selection:
                self._set_status("Sélectionnez une conversation.", "starting")
                return None
            return known.get(selection[0])

        def open_selected(_event=None) -> None:
            conversation = selected()
            if conversation is None:
                return
            dialog.destroy()
            self._load_conversation(conversation.id)

        def rename_selected() -> None:
            conversation = selected()
            if conversation is None:
                return
            title = simpledialog.askstring(
                "Renommer la conversation",
                "Nouveau titre :",
                initialvalue=conversation.title,
                parent=dialog,
            )
            if title is None:
                return
            title = " ".join(title.split())
            if not title:
                return
            conversation.title = title[:80]
            conversation.touch()
            try:
                assert self.store is not None
                self.store.save(conversation)
            except HistoryError as exc:
                messagebox.showerror("Historique", str(exc), parent=dialog)
                return
            if (
                self.current_conversation is not None
                and self.current_conversation.id == conversation.id
            ):
                self.current_conversation.title = conversation.title
                self._update_chat_title()
            refresh()

        def delete_selected() -> None:
            conversation = selected()
            if conversation is None:
                return
            if not messagebox.askyesno(
                "Supprimer la conversation",
                f"Supprimer définitivement « {conversation.title} » ?",
                parent=dialog,
            ):
                return
            try:
                assert self.store is not None
                self.store.delete(conversation.id)
            except HistoryError as exc:
                messagebox.showerror("Historique", str(exc), parent=dialog)
                return
            if (
                self.current_conversation is not None
                and self.current_conversation.id == conversation.id
            ):
                self.history.clear()
                self.display.clear()
                self.chat.configure(state="normal")
                self.chat.delete("1.0", "end")
                self.chat.configure(state="disabled")
                self.current_conversation = None
                self._update_chat_title()
                self._log_system("Conversation supprimée de l'historique.")
            refresh()
            self._set_status("Conversation supprimée.", "idle")

        tree.bind("<Double-1>", open_selected)
        tree.bind("<Return>", open_selected)

        buttons = tk.Frame(dialog, bg=CARD)
        buttons.pack(fill="x", padx=16, pady=(0, 14))
        self._accent_button(buttons, "Ouvrir", open_selected).pack(side="left")
        self._ghost_button(buttons, "Renommer", rename_selected).pack(side="left", padx=(8, 0))
        self._ghost_button(buttons, "Supprimer", delete_selected).pack(side="left", padx=(8, 0))
        self._ghost_button(buttons, "Fermer", dialog.destroy).pack(side="right")

        refresh()
        dialog.bind("<Escape>", lambda _event: dialog.destroy())
        dialog.grab_set()
        tree.focus_set()

    def _load_conversation(self, conversation_id: str) -> None:
        if self.busy:
            self._set_status("Arrêtez la génération avant d'ouvrir une conversation.", "starting")
            return
        if self.store is None:
            return
        try:
            conversation = self.store.load(conversation_id)
        except HistoryError as exc:
            messagebox.showerror("Historique", str(exc), parent=self.root)
            return

        if (
            self.current_conversation is not None
            and self.current_conversation.id != conversation.id
            and self.history
        ):
            self._save_current_conversation(silent=True)

        self.current_conversation = conversation
        self.history = [
            dict(message)
            for message in conversation.messages
            if message.get("role") in {"user", "assistant"}
        ]
        self.files = [
            self._file_from_dict(item)
            for item in conversation.files
            if isinstance(item, dict) and item.get("text")
        ]
        self._render_conversation(conversation)
        self._refresh_file_tree()
        self._update_file_summary()
        self._update_chat_title()
        self._set_status(
            f"Conversation « {conversation.title} » chargée "
            f"({conversation.message_count} message(s)).",
            "ready",
        )
        self.root.after(80, self._focus_input)

    def _render_conversation(self, conversation: Conversation) -> None:
        self.display.clear()
        self.chat.configure(state="normal")
        self.chat.delete("1.0", "end")
        self.chat.configure(state="disabled")
        self._log_system(
            f"Historique — « {conversation.title} » · {conversation.message_count} message(s) · "
            f"modèle {conversation.model or 'inconnu'}"
        )
        for message in conversation.messages:
            role = message.get("role")
            content = str(message.get("content") or "")
            if role not in {"user", "assistant"} or not content:
                continue
            stamp = str(message.get("time") or "")
            label = "Vous" if role == "user" else "Qwen"
            header = f"{label} · {stamp}\n" if stamp else f"{label}\n"
            self._append_chat(header, "role_user" if role == "user" else "role_assistant")
            self._append_chat(content.rstrip() + "\n", "body")
            elapsed = message.get("elapsed")
            try:
                if elapsed is not None:
                    self._append_chat(f"— {float(elapsed):.1f} s\n", "meta")
            except (TypeError, ValueError):
                pass
        self._log_system("Conversation chargée : vous pouvez poursuivre l'échange.")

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
        elif kind == "startup_idle":
            self.server_models = []
            names = self._refresh_model_choices()
            if names:
                self._set_connection(
                    "idle",
                    f"Ollama arrêté — {len(names)} modèle(s) local(aux) détecté(s). "
                    "Cliquez sur « Démarrer Qwen / Ollama ».",
                )
            else:
                self._set_connection(
                    "idle", "Ollama n'est pas démarré — cliquez sur « Démarrer Qwen / Ollama »."
                )
            self.root.after(120, self._focus_input)
        elif kind == "startup_running":
            self._handle_existing_server(list(message[1]))
        elif kind == "local_models":
            self.local_models = list(message[1])
            self._refresh_model_choices()
        elif kind == "host_autodetected":
            new_host = str(message[1])
            models = list(message[2] or [])
            old_host = self.settings.host
            self.settings.host = new_host
            self.settings.save()
            if self._starting:
                self._starting = False
                self.start_btn.configure(state="normal")
            self._log_system(
                f"Ollama détecté sur {new_host} ; l'ancienne adresse {old_host} "
                "ne répondait pas. La configuration a été corrigée automatiquement."
            )
            self._handle_existing_server(models)
        elif kind == "models":
            self._apply_models(message[1], message[2])
        elif kind == "models_clear":
            self.server_models = []
            self._refresh_model_choices()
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
        elif kind == "server_stopped":
            self._stopping = False
            self.start_btn.configure(state="normal")
            self.server_models = []
            names = self._refresh_model_choices()
            pids = [str(pid) for pid in (message[1] or [])]
            detail = (
                "Ollama arrêté (PID " + ", ".join(pids) + ")."
                if pids
                else "Ollama était déjà arrêté."
            )
            if names:
                detail += f" {len(names)} modèle(s) local(aux) disponible(s)."
            self._set_connection("idle", detail)
            self._log_system(
                "Instance Ollama arrêtée. Les discussions restent enregistrées localement ; "
                "cliquez sur « Démarrer Qwen / Ollama » pour la relancer."
            )
        elif kind == "server_stop_error":
            self._stopping = False
            self.start_btn.configure(state="normal")
            detail = str(message[1])
            self._set_status("Échec de l'arrêt d'Ollama.", "error")
            self._log_error(detail)
            # En cas d'échec le serveur est probablement toujours actif : on
            # réactive la possibilité de réessayer.
            self._set_connection("ready", None)
            messagebox.showerror("Arrêter Ollama", detail, parent=self.root)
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
        elif kind == "stats_done":
            self._finish_statistics(message[1])
        elif kind == "stats_error":
            self._finish_statistics(None, str(message[1]))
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
        self.root.bind("<Control-h>", lambda _event: self._open_history())
        self.root.bind("<Control-n>", lambda _event: self._clear_conversation())
        self.root.bind("<Control-d>", lambda _event: self._toggle_theme())

    def _on_close(self) -> None:
        if self.busy and not messagebox.askyesno(
            "Quitter myIA",
            "Une génération est en cours. Quitter quand même ?",
            parent=self.root,
        ):
            return
        self._save_current_conversation(silent=True)
        self.settings.save()
        self._stop_thinking(remove=False)
        self.server_stop.set()
        self.cancel_event.set()
        self.cancel_pull.set()
        try:
            self.root.destroy()
        except tk.TclError:
            pass
