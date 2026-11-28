"""Główne okno aplikacji Audio Splitter w PySide6."""

from __future__ import annotations

import os
import sys
from pathlib import Path

from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import (
    QCloseEvent,
    QDesktopServices,
    QDragEnterEvent,
    QDropEvent,
    QIcon,
    QValidator,
)
from PySide6.QtWidgets import (
    QFileDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from audio_splitter.domain.models import (
    DEFAULT_DURATION_TEXT,
    DEFAULT_SEPARATOR,
    AudioProbeInfo,
    SplitOutcomeStatus,
    SplitProgress,
    SplitResult,
)
from audio_splitter.domain.naming import (
    MAX_SEPARATOR_LENGTH,
    filter_forbidden_windows_chars,
    has_forbidden_windows_chars,
)
from audio_splitter.domain.validation import format_duration_human
from audio_splitter.ui.desktop.controller import MainWindowController

CLOSE_CONFIRM_TITLE = "Potwierdzenie zamknięcia"
CLOSE_CONFIRM_MESSAGE = "Trwa dzielenie nagrania. Przerwać zadanie i zamknąć aplikację?"


class WindowsFilenameSeparatorValidator(QValidator):
    """Blokuje wpisywanie i wklejanie znaków niedozwolonych w nazwach plików Windows."""

    def validate(self, input_text: str, pos: int) -> tuple[QValidator.State, str, int]:
        if len(input_text) > MAX_SEPARATOR_LENGTH:
            return (QValidator.State.Invalid, input_text, pos)
        if has_forbidden_windows_chars(input_text):
            cleaned = filter_forbidden_windows_chars(input_text)
            if cleaned != input_text:
                new_pos = min(pos, len(cleaned))
                return (QValidator.State.Acceptable, cleaned, new_pos)
            return (QValidator.State.Invalid, input_text, pos)
        return (QValidator.State.Acceptable, input_text, pos)


class MainWindow(QMainWindow):
    """Nowoczesny, minimalistyczny interfejs dzielenia nagrań audio w języku polskim."""

    def __init__(
        self,
        controller: MainWindowController,
        *,
        app_icon: QIcon | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._controller = controller
        self._last_result_dir: Path | None = None

        self.setWindowTitle("Audio Splitter")
        self.setMinimumSize(640, 560)
        self.resize(680, 600)
        self.setAcceptDrops(True)
        if app_icon is not None and not app_icon.isNull():
            self.setWindowIcon(app_icon)

        self._build_ui()
        self._connect_signals()
        self._refresh_form_state()

    def _build_ui(self) -> None:
        central = QWidget(self)
        self.setCentralWidget(central)

        root_layout = QVBoxLayout(central)
        root_layout.setContentsMargins(22, 18, 22, 18)
        root_layout.setSpacing(14)

        # Nagłówek
        header_layout = QVBoxLayout()
        header_layout.setSpacing(2)
        title_label = QLabel("Audio Splitter")
        title_label.setObjectName("appTitleLabel")
        subtitle_label = QLabel(
            "Bezstratne dzielenie długich nagrań MP3 i M4A na równe części bez ponownego kodowania"
        )
        subtitle_label.setObjectName("appSubtitleLabel")
        subtitle_label.setWordWrap(True)
        header_layout.addWidget(title_label)
        header_layout.addWidget(subtitle_label)
        root_layout.addLayout(header_layout)

        # Sekcja 1: Plik źródłowy (z obsługą przeciągnij i upuść)
        self.drop_zone_frame = QFrame()
        self.drop_zone_frame.setObjectName("dropZoneFrame")
        self.drop_zone_frame.setProperty("dragActive", False)
        source_layout = QVBoxLayout(self.drop_zone_frame)
        source_layout.setContentsMargins(16, 14, 16, 14)
        source_layout.setSpacing(8)

        source_top_row = QHBoxLayout()
        source_title = QLabel("1. Plik źródłowy (.mp3 lub .m4a)")
        source_title.setObjectName("sectionTitleLabel")
        self.choose_file_button = QPushButton("Wybierz plik…")
        self.choose_file_button.setAccessibleName("Wybierz plik audio do podzielenia")
        source_title.setBuddy(self.choose_file_button)

        source_top_row.addWidget(source_title)
        source_top_row.addStretch(1)
        source_top_row.addWidget(self.choose_file_button)
        source_layout.addLayout(source_top_row)

        self.selected_file_label = QLabel(
            "Nie wybrano pliku (kliknij „Wybierz plik…” lub przeciągnij nagranie tutaj)"
        )
        self.selected_file_label.setWordWrap(True)
        self.duration_info_label = QLabel("Czas trwania nagrania: —")
        self.duration_info_label.setObjectName("fieldHintLabel")

        source_layout.addWidget(self.selected_file_label)
        source_layout.addWidget(self.duration_info_label)
        root_layout.addWidget(self.drop_zone_frame)

        # Sekcja 2: Ustawienia dzielenia, folder docelowy i nazwy części
        settings_card = QFrame()
        settings_card.setObjectName("cardFrame")
        settings_layout = QVBoxLayout(settings_card)
        settings_layout.setContentsMargins(16, 14, 16, 14)
        settings_layout.setSpacing(12)

        settings_title = QLabel("2. Ustawienia części i zapis")
        settings_title.setObjectName("sectionTitleLabel")
        settings_layout.addWidget(settings_title)

        grid = QGridLayout()
        grid.setHorizontalSpacing(12)
        grid.setVerticalSpacing(10)

        # Długość części MM:SS
        duration_label = QLabel("Długość jednej części (MM:SS):")
        self.duration_edit = QLineEdit(DEFAULT_DURATION_TEXT)
        self.duration_edit.setPlaceholderText("30:00")
        self.duration_edit.setMaxLength(5)
        self.duration_edit.setMaximumWidth(120)
        self.duration_edit.setAccessibleName("Długość pojedynczej części w formacie MM:SS")
        duration_label.setBuddy(self.duration_edit)

        duration_hint = QLabel(
            "Zakres od 01:00 do 60:00 (końcówka < 1 s zostaje w przedostatniej części)"
        )
        duration_hint.setObjectName("fieldHintLabel")
        duration_hint.setWordWrap(True)

        duration_row = QHBoxLayout()
        duration_row.setSpacing(10)
        duration_row.addWidget(self.duration_edit)
        duration_row.addWidget(duration_hint, 1)

        grid.addWidget(duration_label, 0, 0, Qt.AlignmentFlag.AlignTop)
        grid.addLayout(duration_row, 0, 1)

        # Folder docelowy
        output_dir_label = QLabel("Folder docelowy:")
        self.output_dir_edit = QLineEdit()
        self.output_dir_edit.setPlaceholderText("Domyślnie folder wybranego pliku źródłowego")
        self.output_dir_edit.setAccessibleName("Ścieżka folderu docelowego")
        output_dir_label.setBuddy(self.output_dir_edit)

        self.choose_dir_button = QPushButton("Zmień…")
        self.choose_dir_button.setAccessibleName("Wybierz folder docelowy")

        dir_row = QHBoxLayout()
        dir_row.setSpacing(8)
        dir_row.addWidget(self.output_dir_edit, 1)
        dir_row.addWidget(self.choose_dir_button)

        grid.addWidget(output_dir_label, 1, 0)
        grid.addLayout(dir_row, 1, 1)

        # Separator nazwy
        separator_label = QLabel("Separator przed numerem:")
        self.separator_edit = QLineEdit(DEFAULT_SEPARATOR)
        self.separator_edit.setPlaceholderText("(pusty – numer bezpośrednio po nazwie)")
        self.separator_edit.setMaximumWidth(180)
        self.separator_edit.setValidator(WindowsFilenameSeparatorValidator(self.separator_edit))
        self.separator_edit.setAccessibleName("Separator nazwy pliku przed numerem części")
        separator_label.setBuddy(self.separator_edit)

        separator_hint = QLabel(
            "Domyślnie _part_ (może być pusty; niedozwolone znaki Windows są blokowane)"
        )
        separator_hint.setObjectName("fieldHintLabel")
        separator_hint.setWordWrap(True)

        sep_row = QHBoxLayout()
        sep_row.setSpacing(10)
        sep_row.addWidget(self.separator_edit)
        sep_row.addWidget(separator_hint, 1)

        grid.addWidget(separator_label, 2, 0)
        grid.addLayout(sep_row, 2, 1)

        # Podgląd wzoru pierwszej nazwy oraz przewidywana liczba części
        preview_title = QLabel("Wzór pierwszej części:")
        self.preview_value_label = QLabel()
        self.preview_value_label.setObjectName("previewBoxLabel")
        self.preview_value_label.setTextInteractionFlags(
            Qt.TextInteractionFlag.TextSelectableByMouse
        )

        self.parts_count_label = QLabel("Przewidywana liczba części: —")
        self.parts_count_label.setObjectName("fieldHintLabel")

        preview_col = QVBoxLayout()
        preview_col.setSpacing(4)
        preview_col.addWidget(self.preview_value_label)
        preview_col.addWidget(self.parts_count_label)

        grid.addWidget(preview_title, 3, 0, Qt.AlignmentFlag.AlignTop)
        grid.addLayout(preview_col, 3, 1)

        grid.setColumnStretch(1, 1)
        settings_layout.addLayout(grid)
        root_layout.addWidget(settings_card)

        # Sekcja komunikatów walidacji i wyniku
        self.status_banner_label = QLabel()
        self.status_banner_label.setObjectName("validationLabel")
        self.status_banner_label.setWordWrap(True)
        self.status_banner_label.setVisible(False)
        root_layout.addWidget(self.status_banner_label)

        # Sekcja postępu
        progress_row = QVBoxLayout()
        progress_row.setSpacing(6)
        self.progress_text_label = QLabel("Gotowy do pracy.")
        self.progress_text_label.setObjectName("fieldHintLabel")
        self.progress_bar = QProgressBar()
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setValue(0)
        progress_row.addWidget(self.progress_text_label)
        progress_row.addWidget(self.progress_bar)
        root_layout.addLayout(progress_row)

        root_layout.addStretch(1)

        # Dolny pasek akcji
        actions_row = QHBoxLayout()
        actions_row.setSpacing(10)

        self.open_output_button = QPushButton("Otwórz folder wynikowy")
        self.open_output_button.setVisible(False)

        self.cancel_button = QPushButton("Anuluj")
        self.cancel_button.setObjectName("cancelButton")
        self.cancel_button.setEnabled(False)

        self.start_button = QPushButton("Podziel nagranie")
        self.start_button.setObjectName("primaryButton")
        self.start_button.setDefault(True)

        actions_row.addWidget(self.open_output_button)
        actions_row.addStretch(1)
        actions_row.addWidget(self.cancel_button)
        actions_row.addWidget(self.start_button)
        root_layout.addLayout(actions_row)

        # Jawna, logiczna kolejność tabulacji
        self.setTabOrder(self.choose_file_button, self.duration_edit)
        self.setTabOrder(self.duration_edit, self.output_dir_edit)
        self.setTabOrder(self.output_dir_edit, self.choose_dir_button)
        self.setTabOrder(self.choose_dir_button, self.separator_edit)
        self.setTabOrder(self.separator_edit, self.start_button)
        self.setTabOrder(self.start_button, self.cancel_button)
        self.setTabOrder(self.cancel_button, self.open_output_button)

    def _connect_signals(self) -> None:
        self.choose_file_button.clicked.connect(self._on_choose_file_clicked)
        self.choose_dir_button.clicked.connect(self._on_choose_dir_clicked)
        self.open_output_button.clicked.connect(self._on_open_output_clicked)

        self.duration_edit.textChanged.connect(self._on_form_field_edited)
        self.output_dir_edit.textChanged.connect(self._on_form_field_edited)
        self.separator_edit.textChanged.connect(self._on_separator_changed)

        self.start_button.clicked.connect(self._on_start_clicked)
        self.cancel_button.clicked.connect(self._on_cancel_clicked)

        self._controller.probe_started.connect(self._on_probe_started)
        self._controller.probe_completed.connect(self._on_probe_completed)
        self._controller.probe_error.connect(self._on_probe_error)
        self._controller.split_started.connect(self._on_split_started)
        self._controller.split_progress.connect(self._on_split_progress)
        self._controller.split_completed.connect(self._on_split_completed)

    def load_file_path(self, path: Path) -> None:
        """Ustawia plik wejściowy, podpowiada folder źródłowy i uruchamia walidację."""
        if self._controller.is_splitting:
            return
        resolved = path.expanduser()
        self.output_dir_edit.setText(str(resolved.parent))
        self.open_output_button.setVisible(False)
        self._controller.select_input_file(resolved)

    def _on_choose_file_clicked(self) -> None:
        initial_dir = self.output_dir_edit.text().strip() or str(Path.home())
        selected, _ = QFileDialog.getOpenFileName(
            self,
            "Wybierz plik audio do podzielenia",
            initial_dir,
            "Pliki audio (*.mp3 *.m4a);;Wszystkie pliki (*.*)",
        )
        if selected:
            self.load_file_path(Path(selected))

    def _on_choose_dir_clicked(self) -> None:
        initial_dir = self.output_dir_edit.text().strip() or str(Path.home())
        selected = QFileDialog.getExistingDirectory(
            self,
            "Wybierz folder docelowy",
            initial_dir,
        )
        if selected:
            self.output_dir_edit.setText(str(Path(selected)))

    def _on_separator_changed(self, text: str) -> None:
        cleaned = filter_forbidden_windows_chars(text)[:MAX_SEPARATOR_LENGTH]
        if cleaned != text:
            cursor = self.separator_edit.cursorPosition()
            self.separator_edit.blockSignals(True)
            self.separator_edit.setText(cleaned)
            self.separator_edit.setCursorPosition(min(cursor, len(cleaned)))
            self.separator_edit.blockSignals(False)
        self._refresh_form_state()

    def _on_form_field_edited(self) -> None:
        self._refresh_form_state()

    def _on_probe_started(self, path: Path) -> None:
        self.selected_file_label.setText(f"Wybrany plik: {path.name}")
        self.selected_file_label.setToolTip(str(path))
        self.duration_info_label.setText("Czas trwania nagrania: odczytywanie…")
        self.progress_text_label.setText("Sprawdzanie pliku audio…")
        self._hide_banner()
        self._refresh_form_state()

    def _on_probe_completed(self, info: AudioProbeInfo) -> None:
        human_duration = format_duration_human(info.duration_seconds)
        extra_note = " (okładka zostanie pominięta)" if info.has_attached_pic else ""
        self.selected_file_label.setText(f"Plik: {info.path.name}")
        self.selected_file_label.setToolTip(str(info.path))
        self.duration_info_label.setText(
            f"Czas trwania nagrania: {human_duration} ({info.codec_name.upper()}){extra_note}"
        )
        self.progress_text_label.setText("Plik zweryfikowany – gotowy do podziału.")
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setValue(0)
        self._refresh_form_state()

    def _on_probe_error(self, message: str, hint: str) -> None:
        self.duration_info_label.setText("Czas trwania nagrania: nie udało się odczytać")
        self.progress_text_label.setText("Wybierz prawidłowy plik audio.")
        full_text = f"Błąd pliku: {message}" + (f"\nWskazówka: {hint}" if hint else "")
        self._show_banner(full_text, severity="error")
        self._refresh_form_state()

    def _refresh_form_state(self) -> None:
        if self._controller.is_splitting:
            return

        evaluation = self._controller.evaluate_form(
            duration_text=self.duration_edit.text(),
            separator_text=self.separator_edit.text(),
            output_dir_text=self.output_dir_edit.text(),
        )
        self.preview_value_label.setText(evaluation.preview_filename)

        if evaluation.estimated_parts is not None:
            self.parts_count_label.setText(
                f"Przewidywana liczba części: {evaluation.estimated_parts}"
            )
        else:
            self.parts_count_label.setText("Przewidywana liczba części: —")

        if evaluation.validation_error:
            self._show_banner(f"Uwaga: {evaluation.validation_error}", severity="error")
        elif self.status_banner_label.property("severity") == "error":
            self._hide_banner()

        self.start_button.setEnabled(evaluation.can_start)

    def _on_start_clicked(self) -> None:
        self.open_output_button.setVisible(False)
        error = self._controller.start_split(
            duration_text=self.duration_edit.text(),
            separator_text=self.separator_edit.text(),
            output_dir_text=self.output_dir_edit.text(),
        )
        if error:
            self._show_banner(f"Uwaga: {error}", severity="error")

    def _on_cancel_clicked(self) -> None:
        self.cancel_button.setEnabled(False)
        self.progress_text_label.setText("Anulowanie zadania i czyszczenie plików tymczasowych…")
        self._controller.cancel_split()

    def _on_split_started(self) -> None:
        self._set_inputs_enabled(False)
        self.cancel_button.setEnabled(True)
        self._hide_banner()
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setValue(0)
        self.progress_text_label.setText("Rozpoczynanie dzielenia nagrania…")

    def _on_split_progress(self, progress: SplitProgress) -> None:
        self.progress_text_label.setText(progress.message)
        if progress.percent is not None:
            if self.progress_bar.maximum() == 0:
                self.progress_bar.setRange(0, 100)
            self.progress_bar.setValue(int(round(progress.percent)))
        else:
            # Brak wiarygodnego czasu z FFmpeg -> wskaźnik aktywności bez zmyślonego procentu
            self.progress_bar.setRange(0, 0)

    def _on_split_completed(self, result: SplitResult) -> None:
        self._set_inputs_enabled(True)
        self.cancel_button.setEnabled(False)
        self.progress_bar.setRange(0, 100)

        if result.status == SplitOutcomeStatus.SUCCESS:
            self.progress_bar.setValue(100)
            self.progress_text_label.setText(
                f"Zakończono – utworzono części: {len(result.created_files)}."
            )
            self._show_banner(f"Gotowe: {result.message}", severity="success")
            self._last_result_dir = result.output_dir
            self.open_output_button.setVisible(True)

        elif result.status == SplitOutcomeStatus.CANCELLED:
            self.progress_bar.setValue(0)
            self.progress_text_label.setText("Zadanie zostało anulowane.")
            self._show_banner(f"Anulowano: {result.message}", severity="warning")
            if result.created_files:
                self._last_result_dir = result.output_dir
                self.open_output_button.setVisible(True)

        else:
            self.progress_bar.setValue(0)
            self.progress_text_label.setText("Zadanie zakończyło się błędem.")
            text = f"Błąd: {result.message}"
            if result.remediation_hint:
                text += f"\nWskazówka: {result.remediation_hint}"
            self._show_banner(text, severity="error")
            if result.created_files:
                self._last_result_dir = result.output_dir
                self.open_output_button.setVisible(True)

        self._refresh_form_state()

    def _on_open_output_clicked(self) -> None:
        target = self._last_result_dir or Path(self.output_dir_edit.text().strip())
        if not target.exists():
            return
        if sys.platform == "win32" and hasattr(os, "startfile"):
            os.startfile(str(target))
        else:
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(target)))

    def _set_inputs_enabled(self, enabled: bool) -> None:
        self.choose_file_button.setEnabled(enabled)
        self.duration_edit.setEnabled(enabled)
        self.output_dir_edit.setEnabled(enabled)
        self.choose_dir_button.setEnabled(enabled)
        self.separator_edit.setEnabled(enabled)
        self.start_button.setEnabled(enabled)
        self.setAcceptDrops(enabled)

    def _show_banner(self, text: str, *, severity: str) -> None:
        self.status_banner_label.setProperty("severity", severity)
        self.status_banner_label.setText(text)
        self.status_banner_label.setVisible(True)
        style = self.status_banner_label.style()
        if style is not None:
            style.unpolish(self.status_banner_label)
            style.polish(self.status_banner_label)

    def _hide_banner(self) -> None:
        self.status_banner_label.clear()
        self.status_banner_label.setProperty("severity", "")
        self.status_banner_label.setVisible(False)

    # Przeciągnij i upuść (Drag & Drop)
    def dragEnterEvent(self, event: QDragEnterEvent) -> None:
        if not self._controller.is_splitting and event.mimeData().hasUrls():
            urls = [u for u in event.mimeData().urls() if u.isLocalFile()]
            if urls:
                self._set_drag_highlight(True)
                event.acceptProposedAction()
                return
        event.ignore()

    def dragLeaveEvent(self, event: object) -> None:
        self._set_drag_highlight(False)

    def dropEvent(self, event: QDropEvent) -> None:
        self._set_drag_highlight(False)
        if self._controller.is_splitting or not event.mimeData().hasUrls():
            event.ignore()
            return

        local_files = [Path(u.toLocalFile()) for u in event.mimeData().urls() if u.isLocalFile()]
        if not local_files:
            event.ignore()
            return
        if len(local_files) > 1:
            self._show_banner(
                "Uwaga: Przeciągnij pojedynczy plik audio (.mp3 lub .m4a).",
                severity="warning",
            )
            event.acceptProposedAction()
            return

        self.load_file_path(local_files[0])
        event.acceptProposedAction()

    def _set_drag_highlight(self, active: bool) -> None:
        self.drop_zone_frame.setProperty("dragActive", active)
        style = self.drop_zone_frame.style()
        if style is not None:
            style.unpolish(self.drop_zone_frame)
            style.polish(self.drop_zone_frame)

    # Potwierdzenie zamknięcia okna (X) w trakcie aktywnego zadania
    def closeEvent(self, event: QCloseEvent) -> None:
        if not self._controller.is_splitting:
            self._controller.cancel_and_wait(timeout_ms=2000)
            event.accept()
            return

        confirmed = self._confirm_close_during_split()
        if not confirmed:
            event.ignore()
            return

        self._controller.cancel_and_wait(timeout_ms=10000)
        event.accept()

    def _confirm_close_during_split(self) -> bool:
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Icon.Warning)
        box.setWindowTitle(CLOSE_CONFIRM_TITLE)
        box.setText(CLOSE_CONFIRM_MESSAGE)
        abort_btn = box.addButton("Przerwij i zamknij", QMessageBox.ButtonRole.AcceptRole)
        stay_btn = box.addButton("Pozostań", QMessageBox.ButtonRole.RejectRole)
        box.setDefaultButton(stay_btn)
        box.exec()
        return box.clickedButton() == abort_btn
