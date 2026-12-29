import hashlib
import io
import json
from pathlib import Path

import MaterialX as mx
import pytest
from qtpy import QtCore, QtGui, QtWidgets

from QuiltiX import qx_polyhaven, qx_polyhaven_widget
from QuiltiX.constants import ROOT


@pytest.fixture
def polyhaven_server(monkeypatch, tmp_path):
    assets = {
        "stone": {
            "name": "Stone Wall",
            "category": "Stone/Walls",
            "tags": ["rough", "outdoor"],
            "thumbnail_url": "https://cdn.polyhaven.com/stone.webp",
            "img_version": "v1",
        }
    }
    taxonomy = {"categories": [{"name": "Stone", "path": "Stone", "children": []}]}
    material = (
        b'<materialx version="1.39"><image name="Texture" type="color3">'
        b'<input name="file" type="filename" value="textures/stone_rough_1k.exr"/>'
        b'</image></materialx>'
    )
    texture = b"roughness"

    def entry(url, content):
        return {
            "url": url,
            "size": len(content),
            "md5": hashlib.md5(content, usedforsecurity=False).hexdigest(),
        }

    source = entry("https://dl.polyhaven.org/stone.mtlx", material)
    source["include"] = {"textures/stone_rough_1k.jpg": entry("https://dl.polyhaven.org/rough.jpg", b"jpg")}
    rough = entry("https://dl.polyhaven.org/stone_rough_1k.exr", texture)
    files = {"mtlx": {"1k": {"mtlx": source}}, "Rough": {"1k": {"exr": rough}}}
    responses = {
        f"{qx_polyhaven.API_ROOT}/assets?type=textures": json.dumps(assets).encode(),
        f"{qx_polyhaven.API_ROOT}/taxonomy/textures": json.dumps(taxonomy).encode(),
        f"{qx_polyhaven.API_ROOT}/files/stone": json.dumps(files).encode(),
        source["url"]: material,
        rough["url"]: texture,
        assets["stone"]["thumbnail_url"]: b"thumbnail",
    }
    requests = []

    class Response(io.BytesIO):
        def __init__(self, request):
            super().__init__(responses[request.full_url])
            self.url = request.full_url

        def geturl(self):
            return self.url

    def urlopen(request, timeout):
        assert timeout == 30
        assert "QuiltiX" in request.get_header("User-agent")
        requests.append(request.full_url)
        return Response(request)

    monkeypatch.setattr(qx_polyhaven, "urlopen", urlopen)
    return qx_polyhaven.PolyHaven(tmp_path), assets, files, responses, requests


def test_catalog_cache_and_thumbnail_cache(polyhaven_server):
    client, assets, _, _, requests = polyhaven_server
    assert client.cached_catalog() == (None, False)
    catalog = client.refresh_catalog()
    assert catalog["assets"] == assets
    assert client.cached_catalog() == (catalog, True)
    assert client.thumbnail("stone", assets["stone"]) == b"thumbnail"
    assert client.thumbnail("stone", assets["stone"]) == b"thumbnail"
    assert requests.count(assets["stone"]["thumbnail_url"]) == 1


def test_download_resolves_missing_manifest_texture_and_reuses_files(polyhaven_server):
    client, _, _, _, requests = polyhaven_server
    path, resolution = client.download("stone", "2k", files_hash="abc123")
    assert resolution == "1k"
    document = mx.createDocument()
    mx.readFromXmlFile(document, str(path))
    texture = Path(document.getNode("Texture").getInput("file").getValueString())
    assert texture.is_absolute()
    assert texture.read_bytes() == b"roughness"
    assert client.download("stone", "2k", files_hash="abc123") == (path, "1k")
    assert requests.count(f"{qx_polyhaven.API_ROOT}/files/stone") == 1
    assert requests.count("https://dl.polyhaven.org/stone.mtlx") == 1
    assert requests.count("https://dl.polyhaven.org/stone_rough_1k.exr") == 1


def test_corrupt_download_does_not_publish_file(polyhaven_server):
    client, _, _, responses, _ = polyhaven_server
    responses["https://dl.polyhaven.org/stone_rough_1k.exr"] = b"corrupted"
    with pytest.raises(ValueError, match="checksum"):
        client.download("stone", "1k")
    assert not list(client.directory.rglob("*.part"))
    assert not (client.directory / "textures" / "stone" / "1k" / "stone_1k.mtlx").exists()


def test_cancel_before_request_avoids_network(polyhaven_server):
    _, _, _, _, requests = polyhaven_server
    with pytest.raises(qx_polyhaven.DownloadCancelled):
        qx_polyhaven._read_url("https://api.polyhaven.com/assets", lambda: True)
    assert requests == []


def test_attribution_link_opens_polyhaven(qtbot, tmp_path):
    class UrlHandler(QtCore.QObject):
        def __init__(self):
            super().__init__()
            self.urls = []

        @QtCore.Slot(QtCore.QUrl)
        def open_url(self, url):
            self.urls.append(url.toString())

    handler = UrlHandler()
    QtGui.QDesktopServices.setUrlHandler("https", handler, "open_url")
    widget = qx_polyhaven_widget.PolyHavenWidget(tmp_path)
    qtbot.addWidget(widget)
    try:
        widget.show()
        label = next(label for label in widget.findChildren(QtWidgets.QLabel) if "Visit Poly Haven" in label.text())
        qtbot.mouseClick(label, QtCore.Qt.LeftButton, pos=QtCore.QPoint(25, label.height() // 2))
        qtbot.waitUntil(lambda: handler.urls == ["https://polyhaven.com/"])
    finally:
        QtGui.QDesktopServices.unsetUrlHandler("https")
        widget.shutdown()


@pytest.mark.parametrize("path", ["../outside", "/absolute", "C:/outside", r"..\outside"])
def test_download_rejects_unsafe_paths(polyhaven_server, path):
    client, _, files, responses, _ = polyhaven_server
    url = files["mtlx"]["1k"]["mtlx"]["url"]
    material = f'<materialx><input type="filename" value="{path}"/></materialx>'.encode()
    source = files["mtlx"]["1k"]["mtlx"]
    source["size"] = len(material)
    source["md5"] = hashlib.md5(material, usedforsecurity=False).hexdigest()
    responses[url] = material
    responses[f"{qx_polyhaven.API_ROOT}/files/stone"] = json.dumps(files).encode()
    with pytest.raises(ValueError, match="Invalid Poly Haven asset path"):
        client.download("stone", "1k")


def test_browser_loads_only_when_active_and_filters_locally(qtbot, polyhaven_server, monkeypatch):
    client, assets, _, _, requests = polyhaven_server
    assets["wood"] = {
        "name": "Old Wood",
        "category": "Wood",
        "tags": ["rough", "indoor"],
        "thumbnail_url": "https://cdn.polyhaven.com/wood.webp",
    }
    catalog = {
        "assets": assets,
        "categories": [
            {"name": "Stone", "path": "Stone", "children": [{"name": "Walls", "path": "Stone/Walls"}]},
            {"name": "Wood", "path": "Wood"},
        ],
    }
    monkeypatch.setattr(client, "cached_catalog", lambda: (catalog, True))
    monkeypatch.setattr(client, "thumbnail", lambda *args: b"bad image")
    widget = qx_polyhaven_widget.PolyHavenWidget(client.directory)
    widget.client = client
    qtbot.addWidget(widget)
    widget.show()
    qtbot.wait(50)
    assert widget.catalog is None
    assert requests == []
    widget.set_active(True)
    qtbot.waitUntil(lambda: widget.catalog is not None)
    assert widget.grid.count() == 2
    stone = widget.categories.topLevelItem(1)
    widget.categories.setCurrentItem(stone)
    assert widget.grid.count() == 1
    widget.search.setText("indoor")
    qtbot.waitUntil(lambda: widget.grid.count() == 0)
    widget.search.setText("stone rough")
    qtbot.waitUntil(lambda: widget.grid.count() == 1)
    widget.search.setText("OUTDOOR")
    qtbot.waitUntil(lambda: widget.grid.count() == 1)
    assert widget.grid.item(0).text() == "Stone Wall"
    widget.search.setText("indoor")
    qtbot.waitUntil(lambda: widget.grid.count() == 0)
    assert requests == []
    widget.shutdown()


@pytest.mark.parametrize(
    ("search", "expected_status"),
    [("", "2 textures"), ("stone", "1 textures"), ("missing", "No textures match these filters.")],
)
def test_download_completion_restores_current_texture_count(qtbot, polyhaven_server, search, expected_status):
    client, assets, _, _, _ = polyhaven_server
    assets["wood"] = {"name": "Wood", "tags": []}
    widget = qx_polyhaven_widget.PolyHavenWidget(client.directory)
    widget.client = client
    qtbot.addWidget(widget)
    widget._set_catalog({"assets": assets, "categories": []})
    with QtCore.QSignalBlocker(widget.resolution):
        widget.resolution.setCurrentIndex(widget.resolution.findData("2k"))
    try:
        with qtbot.waitSignal(widget.material_ready):
            widget._download(widget.grid.item(0), "open")
            widget.search.setText(search)
            widget._filter()
            widget.status.setText("Downloading...")
        assert widget.status.text() == expected_status
        assert widget.download_worker is None
        assert widget.progress.isHidden()
    finally:
        widget.shutdown()


def test_dock_does_not_fetch_until_selected(qtbot, quiltix_instance, monkeypatch):
    calls = []

    def cached(_client):
        calls.append("cache")
        return None, False

    def refresh(_client, cancelled):
        calls.append("network")
        return {"assets": {}, "categories": []}

    monkeypatch.setattr(qx_polyhaven.PolyHaven, "cached_catalog", cached)
    monkeypatch.setattr(qx_polyhaven.PolyHaven, "refresh_catalog", refresh)
    editor = quiltix_instance
    editor.show()
    qtbot.wait(100)
    assert calls == []
    assert editor.dockWidgetArea(editor.polyhaven_dock_widget) == QtCore.Qt.RightDockWidgetArea
    assert editor.polyhaven_dock_widget in editor.tabifiedDockWidgets(editor.properties_dock_widget)
    assert editor.polyhaven_dock_widget not in editor.tabifiedDockWidgets(editor.stage_tree_dock_widget)
    editor.polyhaven_dock_widget.raise_()
    qtbot.waitUntil(lambda: "network" in calls)
    qtbot.waitUntil(lambda: editor.polyhaven_widget.catalog_worker is None)
    assert calls == ["cache", "network"]
    tabs = next(
        bar for bar in editor.findChildren(QtWidgets.QTabBar)
        if any(bar.tabText(i) == "Poly Haven" for i in range(bar.count()))
    )
    widget = editor.polyhaven_widget
    assert tabs.mapTo(editor, QtCore.QPoint()).y() < widget.mapTo(editor, QtCore.QPoint()).y()
    assert widget.grab().toImage().pixelColor(1, 1) == editor.properties.grab().toImage().pixelColor(1, 1)
    attribution = next(label for label in widget.findChildren(QtWidgets.QLabel) if "Visit Poly Haven" in label.text())
    assert abs(attribution.geometry().center().y() - widget.status.geometry().center().y()) <= 1
    assert attribution.x() > widget.status.geometry().right()
    assert widget.findChildren(QtWidgets.QLineEdit) == [widget.search]
    assert widget.findChildren(QtWidgets.QListWidget) == [widget.grid]


def test_categories_toggle_preserves_filter_and_expands_grid(qtbot, tmp_path):
    widget = qx_polyhaven_widget.PolyHavenWidget(tmp_path)
    qtbot.addWidget(widget)
    widget.resize(900, 600)
    widget._set_catalog({
        "assets": {
            "stone": {"name": "Stone", "category": "Stone"},
            "wood": {"name": "Wood", "category": "Wood"},
        },
        "categories": [{"name": "Stone", "path": "Stone", "children": []}],
    })
    widget.show()
    widget.categories.setCurrentItem(widget.categories.topLevelItem(1))
    qtbot.wait(50)
    original_width = widget.grid.width()
    assert widget.categories_button.isChecked()
    assert widget.grid.count() == 1
    qtbot.mouseClick(widget.categories_button, QtCore.Qt.LeftButton)
    qtbot.waitUntil(lambda: widget.grid.width() > original_width)
    assert widget.categories.isHidden()
    assert widget.grid.item(0).text() == "Stone"
    qtbot.mouseClick(widget.categories_button, QtCore.Qt.LeftButton)
    qtbot.waitUntil(lambda: widget.categories.isVisible() and widget.grid.width() == original_width)
    assert widget.category == "Stone"
    assert widget.grid.item(0).text() == "Stone"
    widget.shutdown()


@pytest.mark.parametrize("size", [64, 128])
def test_thumbnail_sizes_and_alignment(qtbot, tmp_path, size):
    widget = qx_polyhaven_widget.PolyHavenWidget(tmp_path)
    qtbot.addWidget(widget)
    widget.setStyleSheet((Path(ROOT) / "style.qss").read_text())
    assert widget.grid.iconSize() == QtCore.QSize(64, 64)
    widget.resize(1100, 650)
    widget.show()
    assert not widget.large_thumbnails_button.isChecked()
    qtbot.mouseClick(widget.large_thumbnails_button, QtCore.Qt.LeftButton)
    assert widget.grid.iconSize() == QtCore.QSize(128, 128)
    assert widget.large_thumbnails_button.isChecked()
    if size == 64:
        qtbot.mouseClick(widget.large_thumbnails_button, QtCore.Qt.LeftButton)
    assert widget.grid.iconSize() == QtCore.QSize(size, size)
    assert widget.large_thumbnails_button.isChecked() == (size == 128)

    image = QtGui.QPixmap(256, 256)
    image.fill(QtGui.QColor("red"))
    icon = QtGui.QIcon(image)
    for name in ("Sparse Grass", "Stadium Limestone Gravel Floor", "Stone Tiles 03", "Stony Dirt Path"):
        widget.grid.addItem(QtWidgets.QListWidgetItem(icon, name))
    qtbot.wait(50)
    grid = widget.grid
    rectangles = [grid.visualItemRect(grid.item(i)) for i in range(grid.count())]
    assert rectangles[0].y() == rectangles[1].y()
    assert all(rect.size() == grid.gridSize() for rect in rectangles)
    rendered = grid.viewport().grab().toImage().scaled(grid.viewport().size())
    for rect in rectangles:
        red_pixels = [
            QtCore.QPoint(x, y)
            for y in range(rect.top(), rect.bottom() + 1)
            for x in range(rect.left(), rect.right() + 1)
            if rendered.pixelColor(x, y) == QtGui.QColor("red")
        ]
        assert red_pixels
        assert min(point.y() for point in red_pixels) == rect.y() + 6
        assert max(point.y() for point in red_pixels) - min(point.y() for point in red_pixels) + 1 == size
        assert max(point.x() for point in red_pixels) - min(point.x() for point in red_pixels) + 1 == size
    grid.item(0).setIcon(QtGui.QIcon())
    grid.doItemsLayout()
    assert [grid.visualItemRect(grid.item(i)) for i in range(grid.count())] == rectangles
    widget.shutdown()


def test_browser_fetches_only_visible_thumbnails(qtbot, tmp_path, monkeypatch):
    assets = {
        f"asset_{i:03d}": {
            "name": f"Asset {i:03d}",
            "category": "Stone",
            "tags": [],
            "thumbnail_url": f"https://cdn.polyhaven.com/{i}.webp",
        }
        for i in range(60)
    }
    image = QtGui.QImage(8, 8, QtGui.QImage.Format.Format_RGB32)
    image.fill(QtGui.QColor("red"))
    data = QtCore.QByteArray()
    buffer = QtCore.QBuffer(data)
    buffer.open(QtCore.QIODevice.OpenModeFlag.WriteOnly)
    image.save(buffer, "PNG")
    calls = []
    widget = qx_polyhaven_widget.PolyHavenWidget(tmp_path)
    monkeypatch.setattr(widget.client, "cached_catalog", lambda: ({"assets": assets, "categories": []}, True))
    monkeypatch.setattr(widget.client, "thumbnail", lambda key, *_args: calls.append(key) or bytes(data))
    qtbot.addWidget(widget)
    widget.resize(600, 400)
    widget.show()
    qtbot.wait(50)
    widget.set_active(True)
    qtbot.waitUntil(lambda: widget.catalog is not None and not widget.thumbnail_pending and bool(calls))
    visible = {
        widget.grid.item(i).data(QtCore.Qt.UserRole)
        for i in range(widget.grid.count())
        if widget.grid.visualItemRect(widget.grid.item(i)).intersects(widget.grid.viewport().rect())
    }
    assert set(calls) == visible
    assert len(calls) < len(assets)
    widget.shutdown()


def test_add_material_twice_preserves_connections_and_undo(quiltix_instance, tmp_path):
    graph = quiltix_instance.qx_node_graph
    quiltix_instance.act_ng_abstraction.setChecked(False)
    doc = mx.createDocument()
    group = doc.addNodeGraph("Textures")
    image = group.addNode("image", "Texture", "color3")
    image.addInput("file", "filename").setValueString("texture.png")
    group.addOutput("color", "color3").setConnectedNode(image)
    shader = doc.addNode("standard_surface", "Shader", "surfaceshader")
    shader.addInput("base_color", "color3").setConnectedOutput(group.getOutput("color"))
    material = doc.addMaterialNode("Material")
    material.addInput("surfaceshader", "surfaceshader").setConnectedNode(shader)
    path = tmp_path / "source.mtlx"
    mx.writeToXmlFile(doc, str(path))

    graph.add_polyhaven_material(str(path))
    graph.add_polyhaven_material(str(path))
    saved = graph.get_current_mx_graph_doc()
    assert saved.getNode("Shader").getInput("base_color").getConnectedOutput().getParent().getName() == "Textures"
    assert saved.getNode("Shader_2").getInput("base_color").getConnectedOutput().getParent().getName() == "Textures_2"
    assert saved.getNode("Material_2").getInput("surfaceshader").getConnectedNode().getName() == "Shader_2"
    graph.undo_stack().undo()
    saved = graph.get_current_mx_graph_doc()
    assert saved.getNode("Shader") is not None
    assert saved.getNode("Shader_2") is None
    graph.undo_stack().redo()
    saved = graph.get_current_mx_graph_doc()
    assert saved.getNode("Shader_2").getInput("base_color").getConnectedOutput().getParent().getName() == "Textures_2"
    group = graph.get_node_by_name("Textures_2")
    subgraph = graph.expand_group_node(group)
    assert subgraph.get_node_by_name("Texture") is not None
    graph.collapse_group_node(group)
    assert graph.validate_mtlx_doc(graph.get_current_mx_graph_doc())[0]


def test_failed_add_rolls_back_without_leaving_redo(quiltix_instance, tmp_path, monkeypatch):
    graph = quiltix_instance.qx_node_graph
    existing = mx.createDocument()
    existing.addNode("standard_surface", "Existing", "surfaceshader")
    graph.load_graph_from_mx_doc(existing)
    graph.get_node_by_name("Existing").set_property("base", 0.5)
    previous_undo = graph.undo_stack().undoText()
    doc = mx.createDocument()
    group = doc.addNodeGraph("Group")
    image = group.addNode("image", "Texture", "color3")
    group.addOutput("color", "color3").setConnectedNode(image)
    path = tmp_path / "source.mtlx"
    mx.writeToXmlFile(doc, str(path))

    def fail(*_args):
        raise RuntimeError("Import failed")

    monkeypatch.setattr(graph, "connect_qx_ng_ports_from_mx_ng", fail)
    with pytest.raises(RuntimeError, match="Import failed"):
        graph.add_polyhaven_material(str(path))
    assert [node.name() for node in graph.all_nodes()] == ["Existing"]
    assert graph.get_node_by_name("Existing").get_property("base") == 0.5
    assert graph.undo_stack().undoText() == previous_undo
    assert not graph.undo_stack().canRedo()


def test_open_library_material_does_not_overwrite_cache(quiltix_instance, tmp_path, monkeypatch):
    graph = quiltix_instance.qx_node_graph
    doc = mx.createDocument()
    shader = doc.addNode("standard_surface", "Shader", "surfaceshader")
    material = doc.addMaterialNode("Material")
    material.addInput("surfaceshader", "surfaceshader").setConnectedNode(shader)
    path = tmp_path / "source.mtlx"
    mx.writeToXmlFile(doc, str(path))
    monkeypatch.setattr(QtWidgets.QMessageBox, "question", lambda *args: QtWidgets.QMessageBox.StandardButton.Yes)
    quiltix_instance.open_polyhaven_material(str(path), "open")
    assert graph.get_node_by_name("Material") is not None
    assert quiltix_instance.current_filepath == "untitled"


def test_failed_open_restores_existing_graph(quiltix_instance, tmp_path, monkeypatch):
    graph = quiltix_instance.qx_node_graph
    existing = mx.createDocument()
    existing.setColorSpace("lin_rec709")
    existing.addNode("standard_surface", "Existing", "surfaceshader")
    graph.load_graph_from_mx_doc(existing)
    doc = mx.createDocument()
    shader = doc.addNode("standard_surface", "Shader", "surfaceshader")
    material = doc.addMaterialNode("Material")
    material.addInput("surfaceshader", "surfaceshader").setConnectedNode(shader)
    path = tmp_path / "source.mtlx"
    mx.writeToXmlFile(doc, str(path))
    messages = []
    monkeypatch.setattr(QtWidgets.QMessageBox, "question", lambda *args: QtWidgets.QMessageBox.StandardButton.Yes)
    monkeypatch.setattr(QtWidgets.QMessageBox, "critical", lambda *args: messages.append(args[-1]))

    original_load = graph.load_graph_from_mx_doc

    def fail(document):
        if document.getNode("Shader"):
            graph.clear_session()
            raise RuntimeError("Import failed")
        original_load(document)

    monkeypatch.setattr(graph, "load_graph_from_mx_doc", fail)
    quiltix_instance.open_polyhaven_material(str(path), "open")
    assert graph.get_node_by_name("Existing") is not None
    assert graph.mx_colorspace == "lin_rec709"
    assert len(messages) == 1
    assert "previous graph was restored" in messages[0]
    assert "Import failed" in messages[0]


def test_failed_open_restores_expanded_subgraph(quiltix_instance, tmp_path, monkeypatch):
    graph = quiltix_instance.qx_node_graph
    doc = mx.createDocument()
    group = doc.addNodeGraph("Group")
    node = group.addNode("image", "Texture", "color3")
    node.addInput("file", "filename").setValueString("original.png")
    group.addOutput("color", "color3").setConnectedNode(node)
    graph.load_graph_from_mx_doc(doc)
    subgraph = graph.expand_group_node(graph.get_node_by_name("Group"))
    subgraph.get_node_by_name("Texture").set_property("file", "changed.png")
    shader_doc = mx.createDocument()
    shader = shader_doc.addNode("standard_surface", "Shader", "surfaceshader")
    material = shader_doc.addMaterialNode("Material")
    material.addInput("surfaceshader", "surfaceshader").setConnectedNode(shader)
    path = tmp_path / "source.mtlx"
    mx.writeToXmlFile(shader_doc, str(path))
    messages = []
    monkeypatch.setattr(QtWidgets.QMessageBox, "question", lambda *args: QtWidgets.QMessageBox.StandardButton.Yes)
    monkeypatch.setattr(QtWidgets.QMessageBox, "critical", lambda *args: messages.append(args[-1]))

    original_load = graph.load_graph_from_mx_doc

    def fail(document):
        if document.getNode("Shader"):
            graph.clear_session()
            raise RuntimeError("Import failed")
        original_load(document)

    monkeypatch.setattr(graph, "load_graph_from_mx_doc", fail)
    quiltix_instance.open_polyhaven_material(str(path), "open")
    saved = graph.get_current_mx_graph_doc()
    assert saved.getNodeGraph("Group").getNode("Texture").getInput("file").getValueString() == "changed.png"
    assert "previous graph was restored" in messages[0]
