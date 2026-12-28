import os
import subprocess
import sys
from pathlib import Path

import pytest

from QuiltiX.constants import ROOT


def test_load_plugin_materialxjson(materialxjson_plugin, quiltix_instance):
    assert quiltix_instance.json_serializer
    assert "mimetype" in quiltix_instance.json_serializer.get_json_from_graph()
    assert quiltix_instance.json_serializer.get_json_from_graph()["mimetype"] == "application/mtlx+json"


@pytest.mark.parametrize("enabled", [False, True])
def test_plugin_environment_is_read_at_startup(enabled):
    env = os.environ.copy()
    env.pop("QUILTIX_PLUGIN_PATHS", None)
    if enabled:
        env["QUILTIX_PLUGIN_PATHS"] = str(Path(ROOT).parent.parent / "sample_plugins" / "materialxjson")
    result = subprocess.run(
        [
            sys.executable,
            "-c",
            (
                "from QuiltiX.quiltix import plugin_manager; "
                "print(plugin_manager.has_plugin('MaterialX JSON Serializer'))"
            ),
        ],
        env=env,
        capture_output=True,
        text=True,
        check=True,
        timeout=30,
    )
    assert result.stdout.strip().splitlines()[-1] == str(enabled)
