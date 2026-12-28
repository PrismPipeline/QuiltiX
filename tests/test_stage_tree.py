from pxr import Usd, UsdGeom
from qtpy import QtCore

from QuiltiX.usd_stage_tree import UsdStageTreeWidget


def test_scenegraph_visibility_respects_usd_hierarchy(qtbot):
    stage = Usd.Stage.CreateInMemory()
    parent = UsdGeom.Xform.Define(stage, "/Model")
    visible = UsdGeom.Cube.Define(stage, "/Model/Visible")
    hidden = UsdGeom.Cube.Define(stage, "/Model/Hidden")
    hidden.MakeInvisible()
    UsdGeom.Scope.Define(stage, "/Model/Scope")
    nested = UsdGeom.Cube.Define(stage, "/Model/Scope/Nested")
    stage.DefinePrim("/Model/Materials", "Material")
    tree = UsdStageTreeWidget(stage)
    qtbot.addWidget(tree)

    def button(prim):
        return tree.itemWidget(tree._prim_to_item_map[prim.GetPrim()], 1)

    assert not button(hidden).vis
    qtbot.mouseClick(button(parent), QtCore.Qt.LeftButton)
    assert parent.ComputeVisibility() == UsdGeom.Tokens.invisible
    assert visible.ComputeVisibility() == UsdGeom.Tokens.invisible
    assert nested.ComputeVisibility() == UsdGeom.Tokens.invisible
    assert not button(visible).vis
    assert not button(nested).vis
    assert not visible.GetVisibilityAttr().HasAuthoredValue()

    qtbot.mouseClick(button(parent), QtCore.Qt.LeftButton)
    assert visible.ComputeVisibility() == UsdGeom.Tokens.inherited
    assert hidden.ComputeVisibility() == UsdGeom.Tokens.invisible
    assert nested.ComputeVisibility() == UsdGeom.Tokens.inherited
    assert button(visible).vis
    assert not button(hidden).vis

    tree.refresh_tree()
    assert not button(hidden).vis
    qtbot.mouseClick(button(hidden), QtCore.Qt.LeftButton)
    assert hidden.ComputeVisibility() == UsdGeom.Tokens.inherited

    replacement_stage = Usd.Stage.CreateInMemory()
    replacement_cube = UsdGeom.Cube.Define(replacement_stage, "/Replacement")
    tree.set_stage(replacement_stage)
    qtbot.mouseClick(button(replacement_cube), QtCore.Qt.LeftButton)
    assert replacement_cube.ComputeVisibility() == UsdGeom.Tokens.invisible
