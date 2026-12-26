from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QFrame, QHBoxLayout, QLabel, QListWidget, QListWidgetItem,
    QMainWindow, QStackedWidget, QVBoxLayout, QWidget,
)

STYLE = """
QWidget { background: #0b1020; color: #e8edf7; font-family: "Segoe UI"; font-size: 10pt; }
QFrame#Sidebar { background: #10182b; border: 1px solid #202b42; border-radius: 14px; }
QLabel#Brand { color: #f5f8ff; font-size: 19pt; font-weight: 700; padding: 8px; }
QLabel#Muted { color: #91a0b9; }
QLabel#PageTitle { font-size: 23pt; font-weight: 650; color: #f5f8ff; }
QListWidget { background: transparent; border: none; outline: none; }
QListWidget::item { padding: 13px 12px; border-radius: 8px; color: #aebbd0; }
QListWidget::item:selected { background: #1d3154; color: #ffffff; }
QFrame#Panel { background: #121c30; border: 1px solid #26344e; border-radius: 12px; }
QPushButton { background: #2563eb; color: white; border: 0; border-radius: 8px; padding: 11px 16px; font-weight: 600; }
"""

class MainWindow(QMainWindow):
    PAGES = ["Dashboard", "Create video", "Generation queue", "Video library", "Settings"]

    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle("VidStudio")
        self.resize(1280, 800)
        self.setMinimumSize(1000, 650)
        self.setStyleSheet(STYLE)

        root = QWidget()
        layout = QHBoxLayout(root)
        layout.setContentsMargins(18, 18, 18, 18)
        layout.setSpacing(16)

        sidebar = QFrame()
        sidebar.setObjectName("Sidebar")
        sidebar.setFixedWidth(225)
        side_layout = QVBoxLayout(sidebar)
        side_layout.setContentsMargins(14, 18, 14, 14)

        brand = QLabel("VidStudio")
        brand.setObjectName("Brand")
        side_layout.addWidget(brand)
        subtitle = QLabel("AI VIDEO WORKSPACE")
        subtitle.setObjectName("Muted")
        side_layout.addWidget(subtitle)

        self.navigation = QListWidget()
        for page in self.PAGES:
            QListWidgetItem(page, self.navigation)
        self.navigation.setCurrentRow(0)
        side_layout.addSpacing(24)
        side_layout.addWidget(self.navigation, 1)

        instance = QLabel("GPU INSTANCE\nNot connected")
        instance.setObjectName("Muted")
        side_layout.addWidget(instance)

        content = QVBoxLayout()
        content.setContentsMargins(12, 8, 8, 8)
        self.pages = QStackedWidget()
        for page_name in self.PAGES:
            self.pages.addWidget(self._build_page(page_name))
        content.addWidget(self.pages)

        layout.addWidget(sidebar)
        layout.addLayout(content, 1)
        self.setCentralWidget(root)
        self.navigation.currentRowChanged.connect(self.pages.setCurrentIndex)

    def _build_page(self, name: str) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(12, 10, 12, 10)
        layout.setSpacing(18)

        title = QLabel(name)
        title.setObjectName("PageTitle")
        layout.addWidget(title)

        if name == "Dashboard":
            intro = QLabel("Your local workspace for LTX-2.5 video generation.")
            intro.setObjectName("Muted")
            layout.addWidget(intro)
            cards = QHBoxLayout()
            for heading, value in [
                ("GPU CONNECTION", "Not connected"),
                ("ACTIVE JOBS", "0"),
                ("COMPLETED VIDEOS", "0"),
            ]:
                cards.addWidget(self._panel(heading, value))
            layout.addLayout(cards)
            layout.addWidget(self._panel(
                "GET STARTED",
                "Connect your manually rented Vast.ai instance, then create your first video.",
            ))
            layout.addStretch(1)

        elif name == "Create video":
            layout.addWidget(self._panel(
                "GENERATION WORKSPACE",
                "The prompt editor, LTX-2.5 workflow settings and submit action will be wired in the generation milestone.",
            ))
            layout.addWidget(self._panel("OUTPUT LOCATION", "Choose where completed videos should be saved."))
            layout.addStretch(1)

        elif name == "Generation queue":
            layout.addWidget(self._panel(
                "JOB QUEUE",
                "Your jobs will appear here. V1 processes one generation at a time and keeps job state locally.",
            ))
            layout.addStretch(1)

        elif name == "Video library":
            layout.addWidget(self._panel(
                "LOCAL VIDEO LIBRARY",
                "Completed downloads will be listed here with playback and Open in Explorer actions.",
            ))
            layout.addStretch(1)

        else:
            layout.addWidget(self._panel(
                "VAST.AI CONNECTION",
                "Enter your instance ID and API key here. VidStudio will only connect to an instance you provision manually.",
            ))
            layout.addWidget(self._panel(
                "GENERATION ENGINE",
                "ComfyUI endpoint discovery, health checks and LTX-2.5 workflow configuration.",
            ))
            layout.addWidget(self._panel(
                "LOCAL STORAGE",
                "Select the folder used for downloaded videos. API credentials will be stored in Windows Credential Manager.",
            ))
            layout.addStretch(1)
        return page

    @staticmethod
    def _panel(heading: str, body: str) -> QFrame:
        panel = QFrame()
        panel.setObjectName("Panel")
        box = QVBoxLayout(panel)
        box.setContentsMargins(18, 16, 18, 16)
        label = QLabel(heading)
        label.setObjectName("Muted")
        label.setStyleSheet("font-size: 9pt; font-weight: 700; letter-spacing: 1px;")
        text = QLabel(body)
        text.setWordWrap(True)
        text.setStyleSheet("font-size: 12pt; padding-top: 6px;")
        box.addWidget(label)
        box.addWidget(text)
        return panel
