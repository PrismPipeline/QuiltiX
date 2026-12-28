from pathlib import Path

import helpers
import pytest

from QuiltiX.constants import ROOT


@pytest.fixture
def quiltix_instance(qtbot):
    """
    Args:
        load_shaderball (bool, optional): Start QuiltiX with a Shaderball. Defaults to True.
        load_default_graph (bool, optional): Start QuiltiX with a default graph. Defaults to False.

    Yields:
        QuiltiXWindow: Instance of the QuiltiXWindow class.
    """
    with helpers.quiltix_instance() as editor:
        yield editor


@pytest.fixture
def materialxjson_plugin():
    from QuiltiX.quiltix import plugin_manager

    plugin_name = "MaterialX JSON Serializer"
    already_loaded = plugin_manager.has_plugin(plugin_name)
    if not already_loaded:
        plugin_path = Path(ROOT).parent.parent / "sample_plugins" / "materialxjson"
        plugin_manager.load_plugins_from_dir(plugin_path)
    try:
        yield
    finally:
        if not already_loaded and plugin_manager.has_plugin(plugin_name):
            plugin_manager.unregister(name=plugin_name)
