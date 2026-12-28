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


def apply_download_colors(progress_bar, history, *, surface, text, accent, accent_text):
    if toga.backend == "toga_winforms":
        history.style.background_color = surface
        history.style.color = text
    elif toga.backend == "toga_qt":
        from PySide6.QtGui import QColor, QPalette

        progress = progress_bar._impl.native
        palette = progress.palette()
        palette.setColor(QPalette.ColorRole.Base, QColor(surface))
        palette.setColor(QPalette.ColorRole.Highlight, QColor(accent))
        palette.setColor(QPalette.ColorRole.Text, QColor(text))
        palette.setColor(QPalette.ColorRole.HighlightedText, QColor(accent_text))
        progress.setPalette(palette)

        view = history._impl.native
        palette = view.palette()
        palette.setColor(QPalette.ColorRole.Base, QColor(surface))
        palette.setColor(QPalette.ColorRole.Text, QColor(text))
        palette.setColor(QPalette.ColorRole.Button, QColor(accent))
        palette.setColor(QPalette.ColorRole.ButtonText, QColor(accent_text))
        palette.setColor(QPalette.ColorRole.Highlight, QColor("#493327"))
        view.setPalette(palette)
        view.viewport().setPalette(palette)
        _apply_history_text_colors(
            history,
            title_color=text,
            subtitle_color="#C5AD99",
            extension_colors={".mp4": accent, ".mp3": "#8CDCC2"},
        )


def _apply_history_text_colors(history, *, title_color, subtitle_color, extension_colors):
    from PySide6.QtCore import Qt
    from PySide6.QtGui import QColor, QFont, QFontMetrics
    from PySide6.QtWidgets import QListView, QStyle
    from toga_qt.widgets.detailedlist import DetailedListDelegate

    class HistoryDelegate(DetailedListDelegate):
        def sizeHint(self, options, index):
            size = super().sizeHint(options, index)
            size.setWidth(min(size.width(), self.native.viewport().width()))
            return size

        def paint(self, painter, options, index):
            self.initStyleOption(options, index)
            if not options.state & QStyle.StateFlag.State_Selected:
                options.state &= ~QStyle.StateFlag.State_HasFocus
            style = options.widget.style()
            style.drawControl(QStyle.ControlElement.CE_ItemViewItem, options, painter, options.widget)

            title, subtitle = self.impl._format_missing(index.data(Qt.ItemDataRole.UserRole))
            text_rect = style.subElementRect(QStyle.SubElement.SE_ItemViewItemText, options, options.widget.viewport())
            actions = (
                (self.impl.primary_action_enabled, self.impl.interface._primary_action, "primary"),
                (self.impl.secondary_action_enabled, self.impl.interface._secondary_action, "secondary"),
            )
            button_rects = self._button_rects(index)
            text_right = min(
                (rect.left() - 4 for (enabled, label, _), rect in zip(actions, button_rects) if enabled and label),
                default=text_rect.right(),
            )
            width = max(0, text_right - text_rect.left())
            x = text_rect.left()
            y = options.rect.top()
            title_metrics = QFontMetrics(options.font)
            subtitle_font = QFont(options.font)
            subtitle_font.setPointSizeF(subtitle_font.pointSizeF() * 0.89)
            subtitle_metrics = QFontMetrics(subtitle_font)

            painter.save()
            painter.setFont(options.font)
            self._draw_filename(painter, title_metrics, title, x, y + title_metrics.ascent(), width)
            painter.setFont(subtitle_font)
            painter.setPen(QColor(subtitle_color))
            clipped_subtitle = subtitle_metrics.elidedText(subtitle, Qt.TextElideMode.ElideRight, width)
            painter.drawText(x, y + title_metrics.lineSpacing() + subtitle_metrics.ascent(), clipped_subtitle)
            painter.restore()

            for (enabled, label, role), rect in zip(actions, button_rects):
                if enabled and label:
                    self._draw_button(options, painter, label, rect, (role, index))

        def _draw_filename(self, painter, metrics, filename, x, y, width):
            stem, dot, extension = filename.rpartition(".")
            suffix = dot + extension
            suffix_color = extension_colors.get(suffix.lower())
            suffix_width = metrics.horizontalAdvance(suffix) if suffix_color else 0

            painter.setPen(QColor(title_color))
            if not suffix_color or suffix_width > width:
                painter.drawText(x, y, metrics.elidedText(filename, Qt.TextElideMode.ElideRight, width))
                return

            clipped_stem = metrics.elidedText(stem, Qt.TextElideMode.ElideRight, width - suffix_width)
            painter.drawText(x, y, clipped_stem)
            painter.setPen(QColor(suffix_color))
            painter.drawText(x + metrics.horizontalAdvance(clipped_stem), y, suffix)

    impl = history._impl
    view = impl.native
    delegate = HistoryDelegate(impl, parent=view)
    impl.native_delegate = delegate
    view.delegate = delegate
    view.setItemDelegate(delegate)
    view.setResizeMode(QListView.ResizeMode.Adjust)
