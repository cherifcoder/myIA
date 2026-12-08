"""Point d'entrée de myIA.

Usage :
    python main.py
"""

from __future__ import annotations

import sys
import traceback
from datetime import datetime

from myia.app import MyIAApp, create_root
from myia.config import app_data_dir

LOG_PATH = app_data_dir() / "myia.log"


def enable_windows_dpi_awareness() -> None:
    """Évite le rendu flou sur les écrans Windows à forte densité."""

    if sys.platform != "win32":
        return
    try:
        import ctypes

        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("myIA.local.assistant")
        ctypes.windll.shcore.SetProcessDpiAwareness(1)
    except Exception:  # noqa: BLE001
        try:
            import ctypes

            ctypes.windll.user32.SetProcessDPIAware()
        except Exception:  # noqa: BLE001
            pass


def install_exception_hook() -> None:
    """Journalise les erreurs inattendues et prévient l'utilisateur."""

    def hook(exc_type, exc, tb) -> None:  # type: ignore[no-untyped-def]
        details = "".join(traceback.format_exception(exc_type, exc, tb))
        try:
            with LOG_PATH.open("a", encoding="utf-8") as handle:
                handle.write(f"\n=== {datetime.now():%Y-%m-%d %H:%M:%S} ===\n{details}\n")
        except OSError:
            pass
        try:
            from tkinter import messagebox

            messagebox.showerror(
                "myIA — erreur inattendue",
                f"{exc}\n\nDétails enregistrés dans :\n{LOG_PATH}",
            )
        except Exception:  # noqa: BLE001
            show_fatal(f"{exc}\n\nDétails : {LOG_PATH}")

    sys.excepthook = hook


def show_fatal(message: str) -> None:
    """Dernier recours quand Tkinter lui-même ne peut pas démarrer."""

    try:
        import ctypes

        ctypes.windll.user32.MessageBoxW(0, message, "myIA", 0x10)
    except Exception:  # noqa: BLE001
        print(message, file=sys.stderr)


def main() -> None:
    enable_windows_dpi_awareness()
    install_exception_hook()

    try:
        root, dnd_enabled = create_root()
    except Exception as exc:  # noqa: BLE001
        show_fatal(
            "Impossible de démarrer l'interface graphique de myIA.\n\n"
            f"{exc}\n\n"
            "Vérifiez que Tkinter est bien installé (python -m tkinter)."
        )
        return

    application = MyIAApp(root, dnd_enabled)
    try:
        root.mainloop()
    except KeyboardInterrupt:
        application._on_close()  # noqa: SLF001 - fermeture propre sur Ctrl+C en console


if __name__ == "__main__":
    main()
