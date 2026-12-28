# Agent Instructions for QuiltiX

## Project Overview
QuiltiX is a graphical node editor for authoring MaterialX-based materials for 3D assets. It integrates with OpenUSD's Hydra for viewport rendering and supports plugin-based extensibility via [pluggy](https://pluggy.readthedocs.io/en/stable/).

## Architecture & Key Components
- **src/QuiltiX/**: Core source code. Main modules include:
  - `quiltix.py`: Application entry point and main window logic.
  - `qx_nodegraph.py`: Node graph management, serialization, deserialization, and MaterialX/OpenUSD integration.
  - `qx_node.py`: Node and port logic, including property and type management.
  - `qx_plugin.py`: Plugin system using pluggy; defines hooks and plugin loading.
- **sample_plugins/**: Example plugins for extending QuiltiX via hooks.
- **tests/**: Pytest-based tests and helpers. Some examples in `examples/` double as test cases.

## Developer Workflows
- **Install**: Use Python 3.13+ and PySide6 6.8.x. See the [README](README.md#installation) for installation instructions.
- **Run**: `python -m QuiltiX` or execute `QuiltiX.bat` (Windows zip)
- **Test**: Install with `python -m pip install -e ".[all]"` to include the test tools and the MaterialX JSON plugin dependency. Install OpenUSD separately (see below), then run `python -m pytest` from the repository root. Some examples can also be run interactively for GUI testing.
- **Plugin Development**:
  - Set `QUILTIX_PLUGIN_PATHS` to the plugin directories themselves, separated by the platform's path separator (`os.pathsep`).
  - Each listed directory must contain a `plugin.py` with a `plugin_name()` function that returns a string and an optional `is_valid()` function.
  - Implement hooks from `src/QuiltiX/qx_plugin.py` (e.g., `after_ui_init`, `before_mx_import`).

## Patterns & Conventions
- **Node Creation**: Use `QxNodeGraph.create_node_from_mx_node()` and related methods for MaterialX node instantiation.
- **Port Management**: Ports are added via `add_input`/`add_output` and can be deleted using node methods (see `qx_node.py`). Always clear connections before removal.
- **Serialization**: Node graphs are serialized/deserialized for saving/loading MaterialX documents.
- **Environment Variables**: Key integration points (USD, MaterialX, Hydra delegates) are controlled via env vars (see README for details).
- **Custom Node Definitions**: Add MaterialX node definitions by updating `PXR_MTLX_PLUGIN_SEARCH_PATHS`.

## External Dependencies
- **MaterialX**: Installed as a project dependency.
- **OpenUSD**: Install separately for the same Python interpreter. The build must include `pxr.Usdviewq` for the viewport and tests.
- **NodeGraphQt**: Used for node graph UI framework.
- **pluggy**: For plugin management.

## Examples
- See `examples/` for scripts demonstrating node creation and graph manipulation.
- See `sample_plugins/` and `tests/test_plugins.py` for plugin patterns.

## Tips for AI Agents
- Always use the provided node/port creation and deletion methods to maintain graph integrity.
- When updating node types or properties, trigger appropriate refresh and validation methods.
- For plugin hooks, reference `src/QuiltiX/qx_plugin.py` for available extension points.
- When integrating with external renderers or libraries, ensure environment variables are set as described in the README.

---

If any section is unclear or missing important project-specific details, please provide feedback so this guide can be improved.
