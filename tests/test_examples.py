import json
import threading
from pathlib import Path
from tempfile import TemporaryDirectory

import helpers
import MaterialX as mx
import pytest
from qtpy import QtCore, QtWidgets

from QuiltiX import quiltix, qx_examples

REVISION = "a" * 40
MAIN_EXAMPLE = qx_examples.EXAMPLES_ROOT + "StandardSurface/example.mtlx"
INCLUDED_EXAMPLE = qx_examples.EXAMPLES_ROOT + "GltfPbr/included.mtlx"


@pytest.fixture
def upstream(monkeypatch):
    files = {
        MAIN_EXAMPLE: b"""<materialx version="1.39" fileprefix="../../../Images/"
            xmlns:xi="http://www.w3.org/2001/XInclude">
          <xi:include href="../GltfPbr/included.mtlx" />
          <image name="shared" type="color3">
            <input name="file" type="filename" value="shared.png" />
          </image>
          <image name="duplicate" type="color3">
            <input name="file" type="filename" value="shared.png" />
          </image>
          <nodegraph name="nested" fileprefix="textures/">
            <image name="normal" type="vector3">
              <input name="file" type="filename" value="normal.png" />
            </image>
          </nodegraph>
        </materialx>""",
        INCLUDED_EXAMPLE: b"""<materialx version="1.39" fileprefix="boombox/">
          <image name="included" type="color3">
            <input name="file" type="filename" value="color.png" />
          </image>
        </materialx>""",
        "resources/Images/shared.png": b"shared texture",
        qx_examples.EXAMPLES_ROOT + "StandardSurface/textures/normal.png": b"normal texture",
        qx_examples.EXAMPLES_ROOT + "GltfPbr/boombox/color.png": b"color texture",
        "resources/Materials/TestSuite/other.mtlx": b"not an example",
    }
    tree = {"truncated": False, "tree": [{"type": "blob", "path": path} for path in files]}
    responses = {
        f"{qx_examples.API_ROOT}/git/ref/heads/main": json.dumps({"object": {"sha": REVISION}}).encode(),
        f"{qx_examples.API_ROOT}/git/trees/{REVISION}?recursive=1": json.dumps(tree).encode(),
    }
    responses.update({f"{qx_examples.RAW_ROOT}/{REVISION}/{path}": content for path, content in files.items()})
    requests = []

    def read_url(url):
        requests.append(url)
        return responses[url]

    monkeypatch.setattr(qx_examples, "_read_url", read_url)
    return responses, requests


def test_examples_include_nested_materials_but_not_test_suite(upstream):
    repository = qx_examples.MaterialXExamples()
    assert repository.list_examples() == [INCLUDED_EXAMPLE, MAIN_EXAMPLE]
    assert repository.revision == REVISION


def test_download_resolves_includes_shared_textures_and_nested_prefixes(upstream, tmp_path):
    _, requests = upstream
    repository = qx_examples.MaterialXExamples()
    repository.list_examples()
    path = repository.download(MAIN_EXAMPLE, tmp_path)
    assert path.is_relative_to(tmp_path)

    doc = mx.createDocument()
    mx.readFromXmlFile(doc, str(path))
    for node, expected in [
        (doc.getNode("shared"), b"shared texture"),
        (doc.getNode("duplicate"), b"shared texture"),
        (doc.getNode("included"), b"color texture"),
        (doc.getNodeGraph("nested").getNode("normal"), b"normal texture"),
    ]:
        texture_path = Path(node.getInput("file").getResolvedValueString())
        assert texture_path.is_absolute()
        assert texture_path.is_relative_to(tmp_path)
        assert texture_path.read_bytes() == expected

    assert requests.count(f"{qx_examples.RAW_ROOT}/{REVISION}/resources/Images/shared.png") == 1


@pytest.mark.parametrize("filename", ["missing.png", "../../../../../../outside.png"])
def test_missing_or_outside_texture_fails_explicitly(upstream, tmp_path, filename):
    responses, _ = upstream
    responses[f"{qx_examples.RAW_ROOT}/{REVISION}/{MAIN_EXAMPLE}"] = (
        f'<materialx><image><input type="filename" value="{filename}" /></image></materialx>'
    ).encode()
    repository = qx_examples.MaterialXExamples()
    repository.list_examples()

    with pytest.raises(ValueError, match="repository"):
        repository.download(MAIN_EXAMPLE, tmp_path)
    assert not (tmp_path / MAIN_EXAMPLE).exists()


@pytest.mark.parametrize("activation", ["ok", "double-click"])
def test_example_dialog_downloads_selected_material(qtbot, upstream, activation):
    dialog = qx_examples.LoadExampleDialog()
    qtbot.addWidget(dialog)
    dialog.show()
    qtbot.waitUntil(lambda: dialog._worker is None and dialog.examples.count() == 2)
    item = dialog.examples.findItems("StandardSurface/example.mtlx", QtCore.Qt.MatchExactly)[0]
    dialog.examples.setCurrentItem(item)

    try:
        with qtbot.waitSignal(dialog.accepted):
            if activation == "ok":
                qtbot.mouseClick(dialog.buttons.button(QtWidgets.QDialogButtonBox.Ok), QtCore.Qt.LeftButton)
            else:
                qtbot.mouseClick(
                    dialog.examples.viewport(),
                    QtCore.Qt.LeftButton,
                    pos=dialog.examples.visualItemRect(item).center(),
                )
                qtbot.mouseDClick(
                    dialog.examples.viewport(),
                    QtCore.Qt.LeftButton,
                    pos=dialog.examples.visualItemRect(item).center(),
                )
        assert Path(dialog.example_path).is_file()
        assert dialog.download_directory is not None
        assert Path(dialog.example_path).is_relative_to(Path(dialog.download_directory.name))
    finally:
        if dialog.download_directory is not None:
            dialog.download_directory.cleanup()


@pytest.mark.parametrize("operation", ["list_examples", "download"])
def test_example_dialog_reports_network_errors(qtbot, monkeypatch, upstream, operation):
    messages = []
    monkeypatch.setattr(
        QtWidgets.QMessageBox, "critical", staticmethod(lambda parent, title, text: messages.append(text))
    )

    def fail(*args):
        raise OSError("Network unavailable")

    monkeypatch.setattr(qx_examples.MaterialXExamples, operation, fail)
    dialog = qx_examples.LoadExampleDialog()
    qtbot.addWidget(dialog)
    dialog.show()
    if operation == "download":
        qtbot.waitUntil(lambda: dialog._worker is None and dialog.examples.count() == 2)
        qtbot.mouseClick(dialog.buttons.button(QtWidgets.QDialogButtonBox.Ok), QtCore.Qt.LeftButton)
    qtbot.waitUntil(lambda: bool(messages))
    assert messages == ["Network unavailable"]
    assert dialog.isVisible()
    assert dialog.download_directory is None
    assert not dialog.progress.isVisible()


def test_cancelling_download_waits_for_worker_and_removes_temporary_files(qtbot, monkeypatch, upstream):
    started = threading.Event()
    release = threading.Event()
    directories = []

    def download(repository, example, directory, progress):
        directories.append(directory)
        started.set()
        if not release.wait(5):
            raise TimeoutError("Test download did not resume.")
        return directory / "unused.mtlx"

    monkeypatch.setattr(qx_examples.MaterialXExamples, "download", download)
    dialog = qx_examples.LoadExampleDialog()
    qtbot.addWidget(dialog)
    dialog.show()
    qtbot.waitUntil(lambda: dialog._worker is None and dialog.examples.count() == 2)
    qtbot.mouseClick(dialog.buttons.button(QtWidgets.QDialogButtonBox.Ok), QtCore.Qt.LeftButton)
    try:
        qtbot.waitUntil(started.is_set)
        qtbot.mouseClick(dialog.buttons.button(QtWidgets.QDialogButtonBox.Cancel), QtCore.Qt.LeftButton)
        assert dialog.isVisible()
        with qtbot.waitSignal(dialog.rejected):
            release.set()
        assert not directories[0].exists()
        assert dialog.download_directory is None
    finally:
        release.set()


def test_file_menu_opens_download_and_retains_textures(qtbot, monkeypatch):
    download_directory = TemporaryDirectory(prefix="QuiltiX-example-test-")
    with download_directory as directory:
        path = Path(directory) / "example.mtlx"
        path.write_text(
            """<materialx version="1.39">
              <standard_surface name="surface" type="surfaceshader" />
              <surfacematerial name="material" type="material">
                <input name="surfaceshader" type="surfaceshader" nodename="surface" />
              </surfacematerial>
            </materialx>""",
            encoding="utf-8",
        )
        with helpers.quiltix_instance(load_shaderball=False) as editor:
            editor.stage_ctrl.set_stage(quiltix.usd_stage.create_empty_stage())

            class DownloadDialog(QtWidgets.QDialog):
                def __init__(self, parent):
                    super().__init__(parent)
                    self.download_directory = download_directory
                    self.example_path = str(path)

                def exec_(self):
                    return QtWidgets.QDialog.Accepted

            monkeypatch.setattr(quiltix, "LoadExampleDialog", DownloadDialog)
            action = next(action for action in editor.file_menu.actions() if action.text() == "Load Example...")
            action.trigger()
            assert editor.current_filepath == str(path)
            assert editor.mx_selection_path == str(path)
            assert len(editor.qx_node_graph.all_nodes()) == 2
            assert editor._example_downloads == [download_directory]
