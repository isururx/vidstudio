from __future__ import annotations

from PySide6.QtCore import QSettings, QThread, Signal, Qt
from PySide6.QtWidgets import (
    QFrame, QFormLayout, QHBoxLayout, QLabel, QListWidget, QListWidgetItem,
    QComboBox, QLineEdit, QMainWindow, QPushButton, QStackedWidget, QVBoxLayout, QWidget,
)
import keyring

from vidstudio.services.vast_client import ConnectionResult, VastClient, VastAPIError


KEYRING_SERVICE = "VidStudio"
KEYRING_USERNAME = "vast-api-key"
CADDY_USERNAME_KEY = "caddy-username"
CADDY_PASSWORD_KEY = "caddy-password"


STYLE = """
QWidget { background: #0b1020; color: #e8edf7; font-family: "Segoe UI"; font-size: 10pt; }
QFrame#Sidebar { background: #10182b; border: 1px solid #202b42; border-radius: 14px; }
QLabel#Brand { color: #f5f8ff; font-size: 19pt; font-weight: 700; padding: 8px; }
QLabel#Muted { color: #91a0b9; }
QLabel#PageTitle { font-size: 23pt; font-weight: 650; color: #f5f8ff; }
QListWidget { background: transparent; border: none; outline: none; }
QListWidget::item { padding: 13px 12px; border-radius: 8px; color: #aebbd0; }
QListWidget::item:selected { background: #1d3154; color: #ffffff; }
QFrame#Panel { background: transparent; border: none; }
QLineEdit { background: #111b2e; color: #f2f6ff; border: 1px solid #33435f; border-radius: 7px; padding: 10px; selection-background-color: #2563eb; }
QLineEdit:focus { border: 1px solid #4d86f7; }
QPushButton { background: #2563eb; color: white; border: 0; border-radius: 8px; padding: 11px 16px; font-weight: 600; }
QPushButton:hover { background: #3475ff; }
QPushButton:disabled { background: #26344c; color: #8190a8; }
QPushButton#Secondary { background: #202d45; color: #dce6f6; }
"""


class ConnectionWorker(QThread):
    completed = Signal(object)
    failed = Signal(str)

    def __init__(self, api_key: str, instance_id: int | None = None, list_only: bool = False, caddy_username: str = '', caddy_password: str = '') -> None:
        super().__init__()
        self.instance_id = instance_id
        self.api_key = api_key
        self.list_only = list_only
        self.caddy_username = caddy_username
        self.caddy_password = caddy_password

    def run(self) -> None:
        try:
            client = VastClient(self.api_key)
            result = client.list_running_instances() if self.list_only else client.connect(int(self.instance_id), caddy_username=self.caddy_username, caddy_password=self.caddy_password)
            self.completed.emit(result)
        except (VastAPIError, ValueError) as exc:
            self.failed.emit(str(exc))
        except Exception as exc:
            self.failed.emit(f"Unexpected connection error: {exc}")


class MainWindow(QMainWindow):
    PAGES = ["Dashboard", "Create video", "Generation queue", "Video library", "Settings"]

    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle("VidStudio")
        self.resize(1280, 800)
        self.setMinimumSize(1000, 650)
        self.setStyleSheet(STYLE)
        self.settings = QSettings("VidStudio", "VidStudio")
        self._worker: ConnectionWorker | None = None
        self._active_api_key = ""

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
        for page_name in self.PAGES:
            QListWidgetItem(page_name, self.navigation)
        self.navigation.setCurrentRow(0)
        side_layout.addSpacing(24)
        side_layout.addWidget(self.navigation, 1)

        self.sidebar_connection = QLabel("GPU INSTANCE\nNot connected")
        self.sidebar_connection.setObjectName("Muted")
        self.sidebar_connection.setWordWrap(True)
        side_layout.addWidget(self.sidebar_connection)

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

        self._load_saved_connection()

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
            self.dashboard_connection = self._panel("GPU CONNECTION", "Not connected")
            cards.addWidget(self.dashboard_connection)
            cards.addWidget(self._panel("ACTIVE JOBS", "0"))
            cards.addWidget(self._panel("COMPLETED VIDEOS", "0"))
            layout.addLayout(cards)
            layout.addWidget(self._panel(
                "GET STARTED",
                "Connect your manually rented Vast.ai instance, then create your first video.",
            ))
            connect = QPushButton("Configure GPU connection")
            connect.clicked.connect(lambda: self.navigation.setCurrentRow(4))
            layout.addWidget(connect, alignment=Qt.AlignmentFlag.AlignLeft)
            layout.addStretch(1)

        elif name == "Create video":
            layout.addWidget(self._panel(
                "GENERATION WORKSPACE",
                "The prompt editor, LTX-2.5 workflow settings and submit action will be wired in the next milestone.",
            ))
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
            self.api_key_input = QLineEdit()
            self.api_key_input.setPlaceholderText("Paste your Vast.ai API key")
            self.api_key_input.setEchoMode(QLineEdit.EchoMode.Password)

            saved_key = self._get_saved_api_key()
            if saved_key:
                self.api_key_input.setText(saved_key)

            form = QFormLayout()
            form.setHorizontalSpacing(20)
            form.setVerticalSpacing(14)
            self.caddy_username_input = QLineEdit()
            self.caddy_username_input.setPlaceholderText('Caddy username')
            self.caddy_password_input = QLineEdit()
            self.caddy_password_input.setPlaceholderText('Caddy password')
            self.caddy_password_input.setEchoMode(QLineEdit.EchoMode.Password)
            try:
                self.caddy_username_input.setText(keyring.get_password(KEYRING_SERVICE, CADDY_USERNAME_KEY) or '')
                self.caddy_password_input.setText(keyring.get_password(KEYRING_SERVICE, CADDY_PASSWORD_KEY) or '')
            except Exception:
                pass
            form.addRow('Vast.ai API key', self.api_key_input)
            form.addRow('ComfyUI / Caddy username', self.caddy_username_input)
            form.addRow('ComfyUI / Caddy password', self.caddy_password_input)
            layout.addLayout(form)

            instance_row = QHBoxLayout()
            self.instance_combo = QComboBox()
            self.instance_combo.setMinimumWidth(360)
            self.instance_combo.addItem("Find running instances first", None)
            instance_row.addWidget(self.instance_combo, 1)
            self.refresh_instances_button = QPushButton("Find running instances")
            self.refresh_instances_button.setObjectName("Secondary")
            self.refresh_instances_button.clicked.connect(self._find_running_instances)
            instance_row.addWidget(self.refresh_instances_button)
            layout.addLayout(instance_row)

            self.connect_button = QPushButton("Connect to selected instance")
            self.connect_button.clicked.connect(self._connect_vast)
            self.connect_button.setEnabled(False)
            layout.addWidget(self.connect_button, alignment=Qt.AlignmentFlag.AlignLeft)

            self.connection_status = QLabel("Not connected")
            self.connection_status.setObjectName("Muted")
            self.connection_status.setWordWrap(True)
            layout.addWidget(self.connection_status)

            layout.addWidget(self._panel(
                "HOW CONNECTION WORKS",
                "VidStudio lists your running Vast.ai instances using the account instances API. Select your ComfyUI instance to connect. It never rents, starts, stops or destroys instances.",
            ))
            layout.addStretch(1)

        return page

    @staticmethod
    def _panel(heading: str, body: str) -> QFrame:
        # Transparent content grouping: keep typography, remove filled card backgrounds.
        panel = QFrame()
        panel.setObjectName("Panel")
        box = QVBoxLayout(panel)
        box.setContentsMargins(0, 8, 0, 8)
        box.setSpacing(5)
        label = QLabel(heading)
        label.setObjectName("Muted")
        label.setStyleSheet("font-size: 9pt; font-weight: 700; letter-spacing: 1px;")
        text = QLabel(body)
        text.setWordWrap(True)
        text.setStyleSheet("font-size: 12pt;")
        box.addWidget(label)
        box.addWidget(text)
        return panel

    @staticmethod
    def _get_saved_api_key() -> str | None:
        # Credentials are retrieved from the OS store, never from SQLite/QSettings.
        try:
            return keyring.get_password(KEYRING_SERVICE, KEYRING_USERNAME)
        except Exception:
            return None

    def _load_saved_connection(self) -> None:
        saved_key = self._get_saved_api_key()
        if saved_key:
            self._active_api_key = saved_key

    def _find_running_instances(self) -> None:
        api_key = self.api_key_input.text().strip()
        if not api_key:
            self.connection_status.setText('Enter your Vast.ai API key first.')
            return
        if self._worker and self._worker.isRunning():
            return
        self._active_api_key = api_key
        self.refresh_instances_button.setEnabled(False)
        self.refresh_instances_button.setText('Searching…')
        self.connection_status.setText('Finding running instances in your Vast.ai account…')
        self._worker = ConnectionWorker(api_key, list_only=True)
        self._worker.completed.connect(self._running_instances_found)
        self._worker.failed.connect(self._connection_failed)
        self._worker.finished.connect(self._connection_finished)
        self._worker.start()

    def _running_instances_found(self, instances: list[dict]) -> None:
        self.instance_combo.clear()
        for instance in instances:
            instance_id = instance.get('id')
            if instance_id is None:
                continue
            label = str(instance.get('label') or instance.get('machine_name') or 'Vast.ai instance')
            gpu = str(instance.get('gpu_name') or '')
            status = str(instance.get('actual_status') or instance.get('cur_state') or 'running')
            description = f'{label} · ID {instance_id}'
            if gpu:
                description += f' · {gpu}'
            description += f' · {status}'
            self.instance_combo.addItem(description, int(instance_id))
        if self.instance_combo.count():
            self.connect_button.setEnabled(True)
            self.connection_status.setText(f'Found {self.instance_combo.count()} running instance(s). Select your ComfyUI instance.')
        else:
            self.connect_button.setEnabled(False)
            self.instance_combo.addItem('No running instances found', None)
            self.connection_status.setText('No running Vast.ai instances found. Start one in Vast.ai and refresh.')
        try:
            keyring.set_password(KEYRING_SERVICE, KEYRING_USERNAME, self._active_api_key)
        except Exception:
            pass

    def _connect_vast(self) -> None:
        instance_id = self.instance_combo.currentData()
        api_key = self.api_key_input.text().strip()
        if not instance_id:
            self.connection_status.setText('Find and select a running instance first.')
            return
        if not api_key:
            self.connection_status.setText('Enter your Vast.ai API key.')
            return
        if self._worker and self._worker.isRunning():
            return
        self._active_api_key = api_key
        self.settings.setValue('vast_instance_id', str(instance_id))
        self.connect_button.setEnabled(False)
        self.connect_button.setText('Connecting…')
        self.connection_status.setText('Checking selected instance and ComfyUI port mapping…')
        self._worker = ConnectionWorker(api_key, instance_id=instance_id, caddy_username=self.caddy_username_input.text().strip(), caddy_password=self.caddy_password_input.text())
        self._worker.completed.connect(self._connection_succeeded)
        self._worker.failed.connect(self._connection_failed)
        self._worker.finished.connect(self._connection_finished)
        self._worker.start()

    def _connection_succeeded(self, result: ConnectionResult) -> None:
        try:
            keyring.set_password(KEYRING_SERVICE, KEYRING_USERNAME, self._active_api_key)
            keyring.set_password(KEYRING_SERVICE, CADDY_USERNAME_KEY, self.caddy_username_input.text().strip())
            keyring.set_password(KEYRING_SERVICE, CADDY_PASSWORD_KEY, self.caddy_password_input.text())
            credential_note = 'API key and Caddy credentials saved securely in Windows Credential Manager.'
        except Exception:
            credential_note = "Connection checked, but Windows Credential Manager could not save the API key."

        if result.comfyui_reachable:
            message = (
                f"Connected successfully. Instance {result.instance_id} is {result.instance_status}.\n"
                f"ComfyUI: {result.comfyui_url}\n{result.comfyui_message}\n{credential_note}"
            )
            self.sidebar_connection.setText("GPU INSTANCE\nConnected")
            self.dashboard_connection.findChildren(QLabel)[1].setText("Connected · ComfyUI ready")
        else:
            message = (
                f"Vast.ai instance {result.instance_id} is reachable and its ComfyUI port is mapped.\n"
                f"Endpoint: {result.comfyui_url}\n{result.comfyui_message}\n{credential_note}"
            )
            self.sidebar_connection.setText("GPU INSTANCE\nInstance found · ComfyUI offline")
            self.dashboard_connection.findChildren(QLabel)[1].setText("Instance found · ComfyUI offline")

        self.connection_status.setText(message)

    def _connection_failed(self, message: str) -> None:
        self.connection_status.setText(f"Connection failed: {message}")
        self.sidebar_connection.setText("GPU INSTANCE\nNot connected")
        self.dashboard_connection.findChildren(QLabel)[1].setText("Not connected")

    def _connection_finished(self) -> None:
        self.connect_button.setEnabled(self.instance_combo.currentData() is not None)
        self.connect_button.setText("Connect to selected instance")
        self.refresh_instances_button.setEnabled(True)
        self.refresh_instances_button.setText("Find running instances")
        self._worker = None
