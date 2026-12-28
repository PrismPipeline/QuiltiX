from types import SimpleNamespace

import MaterialX as mx
import pytest
from NodeGraphQt.constants import NodePropWidgetEnum
from NodeGraphQt.qgraphics.pipe import LivePipePolygonItem
from qtpy import QtCore, QtGui

from QuiltiX.qx_node import QxNode
from QuiltiX.qx_nodegraph import QxNodeGraph


def test_live_pipe_pointer_paints_and_restores_painter(qtbot):
    item = LivePipePolygonItem(None)
    item.setPolygon(QtGui.QPolygonF([
        QtCore.QPointF(2, 2), QtCore.QPointF(18, 2), QtCore.QPointF(10, 18)
    ]))
    item.setBrush(QtGui.QColor("red"))
    image = QtGui.QImage(20, 20, QtGui.QImage.Format_ARGB32)
    image.fill(QtCore.Qt.transparent)
    painter = QtGui.QPainter(image)
    original_pen = QtGui.QPen(QtGui.QColor("blue"))
    painter.setPen(original_pen)
    try:
        item.paint(painter, None, None)
        assert painter.pen() == original_pen
    finally:
        painter.end()
    assert image.pixelColor(10, 8) == QtGui.QColor("red")


def test_material_input_uses_noneditable_property(caplog):
    widget_type = QxNode.get_widget_type_from_mx_type("material")
    assert widget_type == NodePropWidgetEnum.QLABEL.value
    assert "Unknown prop type" not in caplog.text


@pytest.mark.parametrize("input_type", ["material", "vector3", "filename"])
def test_missing_materialx_input_value_is_unset(qtbot, input_type):
    graph = QxNodeGraph()
    doc = mx.createDocument()
    node = doc.addNode("test", "node", "material")
    mx_input = node.addInput("in", input_type)
    graph.set_mx_input_value(mx_input, None)
    assert not mx_input.hasValueString()


@pytest.mark.parametrize("ng_abstraction", [False, True])
def test_connected_material_input_without_literal(qtbot, monkeypatch, ng_abstraction):
    graph = QxNodeGraph()
    definitions = mx.createDocument()
    source_def = definitions.addNodeDef("ND_source", "material", "source")
    target_def = definitions.addNodeDef("ND_target", "material", "target")
    target_def.addInput("in", "material")
    node_defs = {"source": source_def, "target": target_def}
    monkeypatch.setattr(graph, "get_mx_node_def", lambda node_type, _: node_defs[node_type])
    parent = SimpleNamespace(act_ng_abstraction=SimpleNamespace(isChecked=lambda: ng_abstraction))
    monkeypatch.setattr(graph, "get_root_graph", lambda: SimpleNamespace(
        widget=SimpleNamespace(parent=lambda: parent)
    ))
    data = {
        "nodes": {
            "source": {"type_": "source", "name": "source", "pos": [0, 0]},
            "target": {
                "type_": "target", "name": "target", "pos": [0, 0],
                "input_ports": [{"name": "in"}],
            },
        },
        "connections": [{"in": ["target", "in"], "out": ["source", "out"]}],
    }

    doc = graph.get_mx_doc_from_serialized_data(data)
    mx_input = doc.getNode("target").getInput("in")
    assert mx_input.getConnectedNode() == doc.getNode("source")
    assert not mx_input.hasValueString()


def test_zero_and_empty_string_materialx_values_are_preserved(qtbot):
    graph = QxNodeGraph()
    doc = mx.createDocument()
    node = doc.addNode("test", "node", "material")
    number = node.addInput("number", "float")
    text = node.addInput("text", "string")
    graph.set_mx_input_value(number, 0.0)
    graph.set_mx_input_value(text, "")
    assert number.getValue() == 0.0
    assert text.hasValueString() and text.getValueString() == ""
