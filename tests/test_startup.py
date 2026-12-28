from pxr import UsdGeom

from tests import helpers


def test_full_window_startup(qtbot):
    with helpers.quiltix_instance(load_shaderball=True, load_default_graph=True) as editor:
        editor.show()
        qtbot.waitExposed(editor, timeout=10000)
        assert editor.isVisible()
        assert editor.qx_node_graph.all_nodes()
        assert editor.stage_ctrl.stage
        assert any(prim.IsA(UsdGeom.Gprim) for prim in editor.stage_ctrl.stage.Traverse())
        assert editor.stage_view_widget.view.isValid()
