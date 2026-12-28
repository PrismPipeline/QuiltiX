from pxr import UsdGeom

from QuiltiX import quiltix
from tests import helpers


def test_full_window_startup(qtbot):
    with helpers.quiltix_instance(load_shaderball=True, load_default_graph=True) as editor:
        editor.show()
        qtbot.waitExposed(editor, timeout=10000)
        assert editor.isVisible()
        nodes = sorted(editor.qx_node_graph.all_nodes(), key=lambda node: node.pos()[0])
        assert len(nodes) == 2
        assert nodes[0].pos()[0] < nodes[1].pos()[0]
        assert nodes[0].pos()[1] == nodes[1].pos()[1]
        assert editor.stage_ctrl.stage
        assert any(prim.IsA(UsdGeom.Gprim) for prim in editor.stage_ctrl.stage.Traverse())
        assert editor.stage_view_widget.view.isValid()


def test_about_includes_loaded_versions_without_submenu(qtbot, monkeypatch):
    messages = []
    monkeypatch.setattr(
        quiltix.QMessageBox, "about",
        staticmethod(lambda parent, title, text: messages.append(text)),
    )
    with helpers.quiltix_instance(load_shaderball=False) as editor:
        menu_actions = editor.menuBar().actions()
        help_action = next(action for action in menu_actions if action.text() == "&Help")
        help_menu = help_action.menu()
        assert all(action.text() != "Loaded Versions" for action in help_menu.actions())
        next(action for action in help_menu.actions() if action.text() == "About QuiltiX").trigger()

        assert len(messages) == 1
        assert f"Version: {editor._version}" in messages[0]
        assert f"USD version: v{'.'.join(str(i) for i in quiltix.Usd.GetVersion())}" in messages[0]
        assert f"MaterialX version: v{quiltix.mx.getVersionString()}" in messages[0]
