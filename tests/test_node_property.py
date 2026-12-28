from NodeGraphQt import BaseNode
from NodeGraphQt.constants import NodePropWidgetEnum

from QuiltiX.qx_node_property import NodePropEditorWidget, PropertiesBinWidget
from QuiltiX.qx_nodegraph import QxNodeGraph


class PropertyTestNode(BaseNode):
    __identifier__ = "tests"
    NODE_NAME = "Property Test"

    def __init__(self):
        super().__init__()
        self.create_property(
            "custom_value", "initial", widget_type=NodePropWidgetEnum.QLINE_EDIT.value, tab="Properties"
        )
        self.current_mx_def = self

    def get_mx_input_name_from_property_name(self, name):
        return name

    def get_widget_type(self, name):
        return self.model.get_widget_type(name)

    def getActiveInput(self, name):
        return None


def test_property_editor_initialization_and_changes(qtbot):
    graph = QxNodeGraph()
    graph.register_node(PropertyTestNode)
    node = graph.create_node("tests.PropertyTestNode")
    editor = NodePropEditorWidget(node=node)
    qtbot.addWidget(editor)

    assert editor.node_id() == node.id
    assert editor.get_widget("name") is editor.name_wgt
    custom_widget = editor.get_widget("custom_value")
    assert custom_widget.get_value() == "initial"

    with qtbot.waitSignal(editor.property_changed) as signal:
        editor.name_wgt.set_value("renamed")
    assert signal.args == [node.id, "name", "renamed"]

    with qtbot.waitSignal(editor.property_changed) as signal:
        custom_widget.set_value("changed")
    assert signal.args == [node.id, "custom_value", "changed"]


def test_properties_bin_updates_node(qtbot):
    graph = QxNodeGraph()
    graph.auto_update_prop = False
    graph.register_node(PropertyTestNode)
    node = graph.create_node("tests.PropertyTestNode")
    properties = PropertiesBinWidget(root_node_graph=graph)
    qtbot.addWidget(properties)

    properties.add_node(node)
    editor = properties._prop_list.cellWidget(0, 0)
    assert editor.node_id() == node.id
    editor.get_widget("custom_value").set_value("changed")
    assert node.get_property("custom_value") == "changed"
