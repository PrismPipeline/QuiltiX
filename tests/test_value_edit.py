import pytest
from NodeGraphQt.custom_widgets.properties_bin.custom_widget_color_picker import (
    PropColorPickerRGB,
    PropColorPickerRGBA,
)
from NodeGraphQt.custom_widgets.properties_bin.custom_widget_value_edit import _NumberValueEdit
from qtpy import QtGui

from QuiltiX.qx_node_property_widgets import QxPropColorPickerRGBAFloat, QxPropColorPickerRGBFloat


@pytest.mark.parametrize(
    ("data_type", "valid_values"),
    [(int, ["0", "123"]), (float, ["0.0", "1,25", "1.25e-3"])],
)
def test_number_validator(qtbot, data_type, valid_values):
    edit = _NumberValueEdit(data_type=data_type)
    qtbot.addWidget(edit)

    for value in valid_values:
        assert edit.validator().validate(value, len(value))[0] == QtGui.QValidator.Acceptable
    assert edit.validator().validate("invalid", 0)[0] == QtGui.QValidator.Invalid


@pytest.mark.parametrize("widget_class", [PropColorPickerRGB, PropColorPickerRGBA])
def test_color_picker_initialization(qtbot, widget_class):
    widget = widget_class()
    qtbot.addWidget(widget)
    assert len(widget.get_value()) in (3, 4)


@pytest.mark.parametrize(
    ("widget_class", "value"),
    [
        (QxPropColorPickerRGBFloat, (0.25, 0.5, 0.75)),
        (QxPropColorPickerRGBAFloat, (0.25, 0.5, 0.75, 1.0)),
    ],
)
def test_quiltix_color_picker_displays_float_values(qtbot, widget_class, value):
    widget = widget_class()
    qtbot.addWidget(widget)
    widget.set_value(value)
    assert tuple(item.get_value() for item in widget._vector._items) == value
