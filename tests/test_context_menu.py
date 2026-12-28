from pathlib import Path

from QuiltiX import qx_nodegraph


def test_load_quiltix_hotkeys(qtbot, monkeypatch):
    graph = qx_nodegraph.QxNodeGraph()
    hotkeys = Path(qx_nodegraph.__file__).parent / "hotkeys" / "hotkeys.json"
    graph.set_context_menu_from_file(str(hotkeys))

    edit_menu = next(item for item in graph.get_context_menu("graph").get_items() if item and item.name() == "&Edit")
    command = edit_menu.get_command("Zoom In")
    values = []
    monkeypatch.setattr(graph, "get_zoom", lambda: 1.0)
    monkeypatch.setattr(graph, "set_zoom", values.append)
    command.run_command()
    assert values == [1.1]


def test_context_menu_preserves_anchor_and_allows_default(qtbot, tmp_path, monkeypatch):
    graph = qx_nodegraph.QxNodeGraph()
    callback = tmp_path / "callbacks.py"
    callback.write_text("def run(graph):\n    graph.set_zoom(2.0)\n", encoding="utf-8")
    values = []
    monkeypatch.setattr(graph, "set_zoom", values.append)

    graph.set_context_menu(
        "graph",
        {"type": "command", "label": "Custom", "file": callback.name, "function_name": "run"},
        anchor_path=str(tmp_path),
    )
    graph.get_context_menu("graph").get_command("Custom").run_command()
    assert values == [2.0]

    graph.set_context_menu("graph", {"type": "separator"})
