"""Configure the application's appearance before creating its widgets."""

import toga


def apply_default_theme() -> None:
    if toga.backend == "toga_qt":
        from PySide6.QtCore import Qt
        from PySide6.QtWidgets import QApplication

        QApplication.styleHints().setColorScheme(Qt.ColorScheme.Dark)
        QApplication.setStyle("Fusion")
    elif toga.backend == "toga_winforms":
        from System.Windows.Forms import Application

        # Older WinForms runtimes have no color-mode API.
        if hasattr(Application, "SetColorMode"):
            from System.Windows.Forms import SystemColorMode

            Application.SetColorMode(SystemColorMode.Dark)
