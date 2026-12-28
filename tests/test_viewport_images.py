import helpers
from pxr import UsdGeom
from qtpy import QtCore
from qtpy.QtTest import QSignalSpy

from QuiltiX.usd_stage import create_empty_stage
from QuiltiX.usd_stage_view import StageViewWidget


def _wait_for_frame(qtbot, view, frame_spy, previous_frames=0):
    qtbot.waitUntil(
        lambda: (
            view.isVisible()
            and view.isValid()
            and bool(view.GetCurrentRendererId())
            and view.IsRendererConverged()
            and frame_spy.count() > previous_frames
        ),
        timeout=10000,
    )


def _capture(view, path):
    image = view.grabFramebuffer()
    assert not image.isNull()
    assert image.width() > 1 and image.height() > 1
    assert image.save(str(path), "PNG")
    return image


def _sampled_pixels(image, stride=8):
    rgb_image = image.convertToFormat(image.Format.Format_RGB32)
    return [
        rgb_image.pixelColor(x, y).getRgb()[:3]
        for y in range(0, rgb_image.height(), stride)
        for x in range(0, rgb_image.width(), stride)
    ]


def test_hydra_viewport_captures_visible_scene_change(qtbot, tmp_path):
    stage = create_empty_stage()
    cube = UsdGeom.Cube.Define(stage, "/World/Cube")
    cube.CreateSizeAttr(2.0)

    viewport = StageViewWidget(stage)
    qtbot.addWidget(viewport)
    viewport.resize(640, 480)
    frame_spy = QSignalSpy(viewport.view.frameSwapped)

    try:
        viewport.show()
        viewport.view.updateGL()
        _wait_for_frame(qtbot, viewport.view, frame_spy)

        renderer_id = viewport.view.GetCurrentRendererId()
        assert renderer_id in viewport.view.GetRendererPlugins()

        visible_image = _capture(viewport.view, tmp_path / "cube-visible.png")
        visible_pixels = _sampled_pixels(visible_image)
        assert len(set(visible_pixels)) > 8

        previous_frames = frame_spy.count()
        UsdGeom.Imageable(cube.GetPrim()).MakeInvisible()
        viewport.view.updateGL()
        _wait_for_frame(qtbot, viewport.view, frame_spy, previous_frames)

        hidden_image = _capture(viewport.view, tmp_path / "cube-hidden.png")
        hidden_pixels = _sampled_pixels(hidden_image)
        assert len(visible_pixels) == len(hidden_pixels)

        changed_pixels = sum(
            max(abs(before - after) for before, after in zip(visible, hidden)) >= 24
            for visible, hidden in zip(visible_pixels, hidden_pixels)
        )
        assert changed_pixels > len(visible_pixels) * 0.005
    finally:
        viewport.close()
        qtbot.wait(0)


def test_scenegraph_toggle_updates_viewport(qtbot, tmp_path):
    stage = create_empty_stage()
    cube = UsdGeom.Cube.Define(stage, "/World/Cube")
    cube.CreateSizeAttr(2.0)

    with helpers.quiltix_instance(load_shaderball=False) as editor:
        editor.stage_ctrl.set_stage(stage)
        viewport = editor.stage_view_widget
        view = viewport.view
        frame_spy = QSignalSpy(view.frameSwapped)
        editor.resize(1280, 800)
        editor.show()
        view.updateGL()
        _wait_for_frame(qtbot, view, frame_spy)
        visible_image = _capture(view, tmp_path / "tree-visible.png")

        tree = editor.stage_tree_widget
        tree.expandAll()
        item = tree._prim_to_item_map[cube.GetPrim()]
        button = tree.itemWidget(item, 1)
        qtbot.waitUntil(button.isVisible)
        previous_frames = frame_spy.count()
        qtbot.mouseClick(button, QtCore.Qt.LeftButton)
        assert cube.ComputeVisibility() == UsdGeom.Tokens.invisible
        _wait_for_frame(qtbot, view, frame_spy, previous_frames)
        hidden_image = _capture(view, tmp_path / "tree-hidden.png")

        visible_pixels = _sampled_pixels(visible_image)
        hidden_pixels = _sampled_pixels(hidden_image)
        assert len(visible_pixels) == len(hidden_pixels)
        changed_pixels = sum(
            max(abs(before - after) for before, after in zip(visible, hidden)) >= 24
            for visible, hidden in zip(visible_pixels, hidden_pixels)
        )
        assert changed_pixels > len(visible_pixels) * 0.005

        previous_frames = frame_spy.count()
        qtbot.mouseClick(button, QtCore.Qt.LeftButton)
        assert cube.ComputeVisibility() == UsdGeom.Tokens.inherited
        _wait_for_frame(qtbot, view, frame_spy, previous_frames)
        restored_image = _capture(view, tmp_path / "tree-restored.png")
        restored_pixels = _sampled_pixels(restored_image)
        assert sum(
            max(abs(before - after) for before, after in zip(visible, restored)) >= 24
            for visible, restored in zip(visible_pixels, restored_pixels)
        ) < changed_pixels * 0.1
