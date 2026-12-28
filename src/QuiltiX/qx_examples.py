import json
import logging
import posixpath
import re
from collections.abc import Callable
from pathlib import Path, PurePosixPath
from tempfile import TemporaryDirectory
from urllib.parse import quote
from urllib.request import Request, urlopen
from xml.etree import ElementTree as ET

from qtpy import QtCore, QtWidgets
from qtpy.QtCore import Signal  # type: ignore

logger = logging.getLogger(__name__)

API_ROOT = "https://api.github.com/repos/AcademySoftwareFoundation/MaterialX"
RAW_ROOT = "https://raw.githubusercontent.com/AcademySoftwareFoundation/MaterialX"
EXAMPLES_ROOT = "resources/Materials/Examples/"
XINCLUDE_NAMESPACE = "http://www.w3.org/2001/XInclude"
XINCLUDE = f"{{{XINCLUDE_NAMESPACE}}}include"
# MaterialX recognizes the literal xi:include prefix, not equivalent namespace aliases.
ET.register_namespace("xi", XINCLUDE_NAMESPACE)


def _read_url(url: str) -> bytes:
    request = Request(url, headers={"User-Agent": "QuiltiX"})
    try:
        with urlopen(request, timeout=30) as response:
            return response.read()
    except OSError as error:
        raise OSError(f"Could not download {url}:\n{error}") from error


def _local_path(directory: Path, repository_path: str) -> Path:
    path = PurePosixPath(repository_path)
    if path.is_absolute() or ".." in path.parts or "\\" in repository_path or ":" in repository_path:
        raise ValueError(f"Invalid MaterialX repository path: {repository_path}")
    return directory.joinpath(*path.parts)


class MaterialXExamples:
    def __init__(self):
        self.revision = ""
        self.files: set[str] = set()

    def list_examples(self) -> list[str]:
        reference = json.loads(_read_url(f"{API_ROOT}/git/ref/heads/main"))
        revision = reference["object"]["sha"]
        if not isinstance(revision, str) or not re.fullmatch(r"[0-9a-f]{40}", revision):
            raise ValueError("GitHub returned an invalid MaterialX revision.")
        tree = json.loads(_read_url(f"{API_ROOT}/git/trees/{revision}?recursive=1"))
        if tree["truncated"]:
            raise ValueError("GitHub returned an incomplete MaterialX file list.")
        files = {entry["path"] for entry in tree["tree"] if entry["type"] == "blob"}
        examples = sorted(
            (path for path in files if path.startswith(EXAMPLES_ROOT) and path.endswith(".mtlx")),
            key=str.casefold,
        )
        if not examples:
            raise ValueError("No MaterialX examples were found in the official repository.")
        self.revision = revision
        self.files = files
        return examples

    def download(self, example: str, directory: Path, progress: Callable[[str], None] = logger.info) -> Path:
        if not self.revision or not example.startswith(EXAMPLES_ROOT) or not example.endswith(".mtlx"):
            raise ValueError(f"Invalid MaterialX example: {example}")
        downloaded: set[str] = set()

        def download_file(repository_path: str) -> Path:
            local_path = _local_path(directory, repository_path)
            if repository_path not in self.files:
                raise ValueError(f"File not found in the MaterialX repository: {repository_path}")
            if repository_path in downloaded:
                return local_path
            progress(f"Downloading {repository_path}...")
            content = _read_url(f"{RAW_ROOT}/{self.revision}/{quote(repository_path, safe='/')}")
            downloaded.add(repository_path)
            local_path.parent.mkdir(parents=True, exist_ok=True)
            if not repository_path.endswith(".mtlx"):
                local_path.write_bytes(content)
                return local_path

            parser = ET.XMLParser(target=ET.TreeBuilder(insert_comments=True))
            root = ET.fromstring(content, parser=parser)
            if root.tag != "materialx":
                raise ValueError(f"Invalid MaterialX document: {repository_path}")
            base = posixpath.dirname(repository_path)

            def localize(element: ET.Element, prefix: str = ""):
                prefix = element.get("fileprefix", prefix)
                if element.tag == XINCLUDE:
                    include = posixpath.normpath(posixpath.join(base, element.attrib["href"]))
                    download_file(include)
                elif element.get("type") == "filename" and element.get("value"):
                    texture = posixpath.normpath(posixpath.join(base, prefix + element.attrib["value"]))
                    texture_path = download_file(texture)
                    # QuiltiX imports filename values without the source document's directory.
                    element.set("value", texture_path.as_posix())
                    element.set("fileprefix", "")
                for child in element:
                    localize(child, prefix)

            localize(root)
            ET.ElementTree(root).write(local_path, encoding="utf-8", xml_declaration=True)
            return local_path

        return download_file(example)


class _DownloadCancelled(Exception):
    pass


class _ExampleWorker(QtCore.QThread):
    progress = Signal(str)

    def __init__(self, repository: MaterialXExamples, example: str | None, parent):
        super().__init__(parent)
        self.repository = repository
        self.example = example
        self.examples: list[str] = []
        self.directory: TemporaryDirectory[str] | None = None
        self.example_path = ""
        self.error: str | None = None

    def _report_progress(self, message: str):
        if self.isInterruptionRequested():
            raise _DownloadCancelled()
        self.progress.emit(message)

    def run(self):
        try:
            if self.example is None:
                self._report_progress("Fetching examples from the official MaterialX repository...")
                self.examples = self.repository.list_examples()
            else:
                self.directory = TemporaryDirectory(prefix="QuiltiX-example-")
                self.example_path = str(
                    self.repository.download(self.example, Path(self.directory.name), self._report_progress)
                )
        except _DownloadCancelled:
            logger.info("MaterialX example download cancelled.")
        except (OSError, ValueError, KeyError, ET.ParseError) as error:
            logger.exception("Could not load the MaterialX example.")
            self.error = str(error)


class LoadExampleDialog(QtWidgets.QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Load Example")
        self.resize(700, 500)
        self.repository = MaterialXExamples()
        self.download_directory: TemporaryDirectory[str] | None = None
        self.example_path = ""
        self._worker: _ExampleWorker | None = None
        self._cancel_requested = False

        self.examples = QtWidgets.QListWidget()
        self.examples.itemDoubleClicked.connect(lambda _item: self.accept())
        self.examples.itemSelectionChanged.connect(self._update_ok_button)
        self.status = QtWidgets.QLabel()
        self.status.setWordWrap(True)
        self.progress = QtWidgets.QProgressBar()
        self.progress.setRange(0, 0)
        self.buttons = QtWidgets.QDialogButtonBox(
            QtWidgets.QDialogButtonBox.StandardButton.Ok | QtWidgets.QDialogButtonBox.StandardButton.Cancel
        )
        self.buttons.accepted.connect(self.accept)
        self.buttons.rejected.connect(self.reject)
        layout = QtWidgets.QVBoxLayout(self)
        layout.addWidget(self.examples)
        layout.addWidget(self.status)
        layout.addWidget(self.progress)
        layout.addWidget(self.buttons)
        self._start_worker()

    def _update_ok_button(self):
        self.buttons.button(QtWidgets.QDialogButtonBox.StandardButton.Ok).setEnabled(
            self._worker is None and self.examples.currentItem() is not None
        )

    def _start_worker(self, example: str | None = None):
        self._worker = _ExampleWorker(self.repository, example, self)
        self._worker.progress.connect(self.status.setText)
        self._worker.finished.connect(self._operation_finished)
        self.examples.setEnabled(False)
        self.progress.show()
        self._update_ok_button()
        self._worker.start()

    def _operation_finished(self):
        worker = self._worker
        assert worker is not None
        self._worker = None
        worker.deleteLater()
        self.progress.hide()
        self.examples.setEnabled(True)
        if self._cancel_requested or worker.error is not None:
            if worker.directory is not None:
                worker.directory.cleanup()
            if self._cancel_requested:
                super().reject()
                return
            if worker.example is None:
                self.status.setText("Could not load examples. Close this window and try again.")
            else:
                self.status.setText("Could not download the example. Press OK to try again.")
            assert worker.error is not None
            QtWidgets.QMessageBox.critical(self, "Load Example", worker.error)
        elif worker.directory is not None:
            self.download_directory = worker.directory
            self.example_path = worker.example_path
            super().accept()
            return
        else:
            for path in worker.examples:
                item = QtWidgets.QListWidgetItem(path.removeprefix(EXAMPLES_ROOT))
                item.setData(QtCore.Qt.ItemDataRole.UserRole, path)
                self.examples.addItem(item)
            self.examples.setCurrentRow(0)
            self.status.setText(f"{len(worker.examples)} examples. Select one and press OK or double-click it.")
        self._update_ok_button()

    def accept(self):
        item = self.examples.currentItem()
        if self._worker is None and item is not None:
            self._start_worker(item.data(QtCore.Qt.ItemDataRole.UserRole))

    def reject(self):
        if self._worker is not None:
            self._cancel_requested = True
            self._worker.requestInterruption()
            self.status.setText("Cancelling after the current network request...")
            self.buttons.setEnabled(False)
            return
        super().reject()
