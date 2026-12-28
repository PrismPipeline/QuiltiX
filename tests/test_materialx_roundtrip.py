import xml.etree.ElementTree as ET

import MaterialX as mx
import pytest
from qtpy import QtWidgets

from QuiltiX.qx_node_property import NodePropEditorWidget


def read_document(path):
    doc = mx.createDocument()
    mx.readFromXmlFile(doc, str(path))
    return doc


def canonical_element(element):
    return (
        element.tag,
        tuple(sorted(element.attrib.items())),
        sorted((canonical_element(child) for child in element), key=repr),
    )


def make_material():
    doc = mx.createDocument()
    image = doc.addNode("image", "Texture", "color3")
    file_input = image.addInput("file", "filename")
    file_input.setValueString("textures/tile.png")
    file_input.setAttribute("colorspace", "srgb_texture")
    image.addInput("uaddressmode", "string").setValueString("")
    shader = doc.addNode("standard_surface", "Shader", "surfaceshader")
    shader.addInput("base", "float").setValue(0.0)
    shader.addInput("specular_roughness", "float").setValue(0.0)
    shader.addInput("base_color", "color3").setConnectedNode(image)
    material = doc.addMaterialNode("Material")
    material.addInput("surfaceshader", "surfaceshader").setConnectedNode(shader)
    return doc


def assert_authored_nodes_preserved(original, saved, library):
    for attr in original.getAttributeNames():
        assert saved.getAttribute(attr) == original.getAttribute(attr)
    assert set(saved.getAttributeNames()) == set(original.getAttributeNames())
    original.importLibrary(library)
    assert {node.getName() for node in original.getNodes()} == {
        node.getName() for node in saved.getNodes()
    }
    for source_node in original.getNodes():
        target_node = saved.getNode(source_node.getName())
        assert target_node.getCategory() == source_node.getCategory()
        assert target_node.getType() == source_node.getType()
        for attr in source_node.getAttributeNames():
            assert target_node.getAttribute(attr) == source_node.getAttribute(attr)
        assert set(target_node.getAttributeNames()) == set(source_node.getAttributeNames()) | {"xpos", "ypos"}
        for source_input in source_node.getInputs():
            target_input = target_node.getInput(source_input.getName())
            assert target_input is not None
            for attr in source_input.getAttributeNames():
                assert target_input.getAttribute(attr) == source_input.getAttribute(attr)
            assert set(target_input.getAttributeNames()) == set(source_input.getAttributeNames())
        definition = source_node.getNodeDef()
        assert definition is not None
        authored_inputs = {item.getName() for item in source_node.getInputs()}
        for target_input in target_node.getInputs():
            if target_input.getName() in authored_inputs:
                continue
            default_input = definition.getActiveInput(target_input.getName())
            assert default_input is not None
            assert target_input.getType() == default_input.getType()
            assert target_input.getValue() == default_input.getValue()
            assert set(target_input.getAttributeNames()) <= {"name", "type", "value"}
        assert {output.getName() for output in target_node.getOutputs()} == {
            output.getName() for output in definition.getActiveOutputs()
        }
        for output in target_node.getOutputs():
            assert output.getType() == definition.getActiveOutput(output.getName()).getType()
            assert set(output.getAttributeNames()) == {"type"}


def test_materialx_file_roundtrip_preserves_authored_data_and_is_stable(
    quiltix_instance, tmp_path, monkeypatch
):
    monkeypatch.setenv("PXR_MTLX_PLUGIN_SEARCH_PATHS", "")
    graph = quiltix_instance.qx_node_graph
    quiltix_instance.act_ng_abstraction.setChecked(False)
    source_path = tmp_path / "source.mtlx"
    saved_path = tmp_path / "saved.mtlx"
    second_path = tmp_path / "second.mtlx"
    mx.writeToXmlFile(make_material(), str(source_path))

    graph.load_graph_from_mx_file(str(source_path))
    graph.save_graph_as_mx_file(str(saved_path))
    source, saved = read_document(source_path), read_document(saved_path)
    assert graph.validate_mtlx_doc(source)[0]
    assert graph.validate_mtlx_doc(saved)[0]
    assert_authored_nodes_preserved(source, saved, graph.mx_library_doc)

    graph.load_graph_from_mx_file(str(saved_path))
    graph.save_graph_as_mx_file(str(second_path))
    assert canonical_element(ET.parse(saved_path).getroot()) == canonical_element(
        ET.parse(second_path).getroot()
    )


@pytest.mark.parametrize("ng_abstraction", [False, True])
def test_nodegraph_interface_and_texture_roundtrip(
    quiltix_instance, tmp_path, monkeypatch, ng_abstraction
):
    monkeypatch.setenv("PXR_MTLX_PLUGIN_SEARCH_PATHS", "")
    graph = quiltix_instance.qx_node_graph
    quiltix_instance.act_ng_abstraction.setChecked(ng_abstraction)
    doc = mx.createDocument()
    doc.setColorSpace("lin_rec709")
    group = doc.addNodeGraph("Textures")
    group.setAttribute("doc", "Texture nodegraph")
    group.setColorSpace("acescg")
    group.addInput("texture_file", "filename").setValueString("textures/tile.png")
    group.getInput("texture_file").setAttribute("doc", "Texture filename interface")
    group.getInput("texture_file").setColorSpace("srgb_texture")
    image = group.addNode("image", "Texture", "color3")
    image.setAttribute("doc", "Texture node")
    image.addInput("file", "filename").setInterfaceName("texture_file")
    image.getInput("file").setAttribute("doc", "Texture filename input")
    output = group.addOutput("color", "color3")
    output.setConnectedNode(image)
    group.addOutput("unused_color", "color3").setConnectedNode(image)
    shader = doc.addNode("standard_surface", "Shader", "surfaceshader")
    shader.addInput("base_color", "color3").setConnectedOutput(output)
    material = doc.addMaterialNode("Material")
    material.addInput("surfaceshader", "surfaceshader").setConnectedNode(shader)
    source_path = tmp_path / "source.mtlx"
    saved_path = tmp_path / "saved.mtlx"
    mx.writeToXmlFile(doc, str(source_path))

    assert graph.validate_mtlx_doc(doc)[0]
    for path in (source_path, saved_path):
        graph.load_graph_from_mx_file(str(path))
        group_node = graph.get_node_by_name("Textures")
        subgraph = graph.expand_group_node(group_node)
        image_node = subgraph.get_node_by_name("Texture")
        assert [port.name() for port in image_node.get_input("file").connected_ports()] == ["texture_file"]
        assert {port.name() for port in image_node.get_output("out").connected_ports()} == {"color", "unused_color"}
        graph.collapse_group_node(group_node)
        graph.save_graph_as_mx_file(str(saved_path))
        saved = read_document(saved_path)
        group = saved.getNodeGraph("Textures")
        assert saved.getColorSpace() == "lin_rec709"
        assert group.getColorSpace() == "acescg"
        assert group.getInput("texture_file").getColorSpace() == "srgb_texture"
        assert not group.getNode("Texture").hasColorSpace()
        assert not group.getNode("Texture").getInput("file").hasColorSpace()
        assert group.getNode("Texture").getInput("file").getActiveColorSpace() == "acescg"
        assert group.getAttribute("doc") == "Texture nodegraph"
        assert group.getInput("texture_file").getAttribute("doc") == "Texture filename interface"
        assert group.getNode("Texture").getAttribute("doc") == "Texture node"
        assert group.getNode("Texture").getInput("file").getAttribute("doc") == "Texture filename input"
        assert group.getInput("texture_file").getValueString() == "textures/tile.png"
        assert group.getNode("Texture").getInput("file").getInterfaceName() == "texture_file"
        assert group.getOutput("color").getConnectedNode().getName() == "Texture"
        assert group.getOutput("unused_color").getConnectedNode().getName() == "Texture"
        assert saved.getNode("Shader").getInput("base_color").getConnectedOutput() == group.getOutput("color")
        assert saved.getNode("Material").getInput("surfaceshader").getConnectedNode().getName() == "Shader"
        assert graph.validate_mtlx_doc(saved)[0]


def test_custom_node_definition_is_used_after_reload(quiltix_instance, tmp_path, monkeypatch):
    monkeypatch.setenv("PXR_MTLX_PLUGIN_SEARCH_PATHS", str(tmp_path))
    graph = quiltix_instance.qx_node_graph
    quiltix_instance.act_ng_abstraction.setChecked(False)
    library = mx.createDocument()
    definition = library.addNodeDef("ND_quiltix_test_value", "float", "quiltix_test_value")
    definition.setNodeGroup("quiltix_test")
    definition.addInput("value", "float").setValue(0.5)
    definition.addInput("enabled", "boolean").setValue(True)
    library_path = tmp_path / "custom_defs.mtlx"
    mx.writeToXmlFile(library, str(library_path))
    graph.load_mx_libraries(library_path=str(library_path))

    doc = mx.createDocument()
    custom = doc.addNode("quiltix_test_value", "Custom", "float")
    custom.addInput("value", "float").setValue(0.75)
    custom.addInput("enabled", "boolean").setValue(False)
    shader = doc.addNode("standard_surface", "Shader", "surfaceshader")
    shader.addInput("base", "float").setConnectedNode(custom)
    material = doc.addMaterialNode("Material")
    material.addInput("surfaceshader", "surfaceshader").setConnectedNode(shader)
    source_path = tmp_path / "source.mtlx"
    saved_path = tmp_path / "saved.mtlx"
    mx.writeToXmlFile(doc, str(source_path))

    assert graph.validate_mtlx_doc(doc)[0]
    for path in (source_path, saved_path):
        graph.load_graph_from_mx_file(str(path))
        graph.save_graph_as_mx_file(str(saved_path))
        saved = read_document(saved_path)
        assert saved.getNode("Custom").getInput("value").getValue() == pytest.approx(0.75)
        assert saved.getNode("Custom").getInput("enabled").getValue() is False
        assert saved.getNode("Shader").getInput("base").getConnectedNode().getName() == "Custom"
        assert graph.validate_mtlx_doc(saved)[0]


@pytest.mark.parametrize(
    ("element", "attribute", "value"),
    [
        ("document", "doc", "authored metadata"),
        ("node", "doc", "authored metadata"),
        ("input", "doc", "authored metadata"),
        ("input", "colorspace", "lin_rec709"),
        ("document", "colorspace", ""),
        ("node", "colorspace", "custom_working_space"),
        ("input", "colorspace", ""),
    ],
)
def test_materialx_metadata_is_preserved(
    quiltix_instance, tmp_path, monkeypatch, element, attribute, value
):
    monkeypatch.setenv("PXR_MTLX_PLUGIN_SEARCH_PATHS", "")
    graph = quiltix_instance.qx_node_graph
    quiltix_instance.act_ng_abstraction.setChecked(False)
    doc = make_material()
    targets = {
        "document": doc,
        "node": doc.getNode("Texture"),
        "input": doc.getNode("Texture").getInput("file"),
    }
    targets[element].setAttribute(attribute, value)
    source_path = tmp_path / "source.mtlx"
    saved_path = tmp_path / "saved.mtlx"
    mx.writeToXmlFile(doc, str(source_path))

    graph.load_graph_from_mx_file(str(source_path))
    graph.save_graph_as_mx_file(str(saved_path))
    saved = read_document(saved_path)
    targets = {
        "document": saved,
        "node": saved.getNode("Texture"),
        "input": saved.getNode("Texture").getInput("file"),
    }
    assert targets[element].hasAttribute(attribute)
    assert targets[element].getAttribute(attribute) == value


@pytest.mark.parametrize("ng_abstraction", [False, True])
def test_documentation_survives_edits_and_repeated_roundtrips(qtbot, quiltix_instance, tmp_path, ng_abstraction):
    graph = quiltix_instance.qx_node_graph
    quiltix_instance.act_ng_abstraction.setChecked(ng_abstraction)
    doc = make_material()
    doc.setAttribute("doc", "Material description")
    doc.setColorSpace("lin_rec709")
    doc.getNode("Texture").setAttribute("doc", "Texture description")
    doc.getNode("Texture").setColorSpace("srgb_texture")
    doc.getNode("Texture").getInput("file").setAttribute("doc", "")
    doc.getNode("Texture").getInput("file").setColorSpace("lin_rec709")
    doc.getNode("Shader").getInput("base_color").setAttribute("doc", "Connected color input")
    graph.load_graph_from_mx_doc(doc)

    texture = graph.get_node_by_name("Texture")
    texture.set_name("RenamedTexture")
    texture.change_type(texture.get_property("type"))
    duplicate_name = next(iter(graph.duplicate_nodes([texture]))).name()
    properties = NodePropEditorWidget(node=texture)
    qtbot.addWidget(properties)
    assert properties.get_widget("_mx_doc") is None
    assert properties.get_widget("_mx_input_docs") is None
    assert properties.get_widget("_mx_colorspace") is None
    assert properties.get_widget("_mx_input_colorspaces") is None
    saved_path = tmp_path / "descriptions.mtlx"

    for _ in range(2):
        graph.save_graph_as_mx_file(str(saved_path))
        saved = read_document(saved_path)
        assert saved.getAttribute("doc") == "Material description"
        assert saved.getColorSpace() == "lin_rec709"
        parent = saved.getNodeGraph("NG_main") or saved
        for name in ("RenamedTexture", duplicate_name):
            saved_texture = parent.getNode(name)
            assert saved_texture.getAttribute("doc") == "Texture description"
            assert saved_texture.getColorSpace() == "srgb_texture"
            assert saved_texture.getInput("file").getColorSpace() == "lin_rec709"
            assert saved_texture.getInput("file").hasAttribute("doc")
            assert saved_texture.getInput("file").getAttribute("doc") == ""
        assert saved.getNode("Shader").getInput("base_color").getAttribute("doc") == "Connected color input"
        graph.load_graph_from_mx_file(str(saved_path))

    graph.load_graph_from_mx_doc(make_material())
    saved = graph.get_current_mx_graph_doc()
    assert not saved.hasAttribute("doc")
    assert not saved.hasColorSpace()
    parent = saved.getNodeGraph("NG_main") or saved
    assert not parent.getNode("Texture").hasAttribute("doc")
    assert not parent.getNode("Texture").hasColorSpace()
    assert not parent.getNode("Texture").getInput("file").hasAttribute("doc")
    assert parent.getNode("Texture").getInput("file").getColorSpace() == "srgb_texture"


@pytest.mark.parametrize("ng_abstraction", [False, True])
def test_colorspace_overrides_and_untagged_inputs_survive_roundtrip(quiltix_instance, tmp_path, ng_abstraction):
    graph = quiltix_instance.qx_node_graph
    quiltix_instance.act_ng_abstraction.setChecked(ng_abstraction)
    doc = make_material()
    doc.setColorSpace("lin_rec709")
    doc.getNode("Texture").getInput("file").removeAttribute("colorspace")
    node_override = doc.addNode("image", "NodeOverride", "color3")
    node_override.setColorSpace("srgb_texture")
    node_override.addInput("file", "filename").setValueString("textures/color.png")
    input_override = doc.addNode("image", "InputOverride", "color3")
    input_override.setColorSpace("srgb_texture")
    input_override.addInput("file", "filename").setValueString("textures/data.png")
    input_override.getInput("file").setColorSpace("none")
    color = doc.getNode("Shader").addInput("emission_color", "color3")
    color.setValue(mx.Color3(0.25, 0.5, 0.75))
    color.setColorSpace("srgb_texture")
    graph.load_graph_from_mx_doc(doc)
    saved_path = tmp_path / "colorspaces.mtlx"

    for _ in range(2):
        graph.save_graph_as_mx_file(str(saved_path))
        saved = read_document(saved_path)
        assert saved.getColorSpace() == "lin_rec709"
        parent = saved.getNodeGraph("NG_main") or saved
        inherited = parent.getNode("Texture").getInput("file")
        assert not inherited.hasColorSpace()
        assert inherited.getActiveColorSpace() == "lin_rec709"
        node = parent.getNode("NodeOverride")
        assert node.getColorSpace() == "srgb_texture"
        assert not node.getInput("file").hasColorSpace()
        assert node.getInput("file").getActiveColorSpace() == "srgb_texture"
        override = parent.getNode("InputOverride").getInput("file")
        assert override.getColorSpace() == "none"
        assert override.getActiveColorSpace() == "none"
        color = saved.getNode("Shader").getInput("emission_color")
        assert color.getColorSpace() == "srgb_texture"
        assert tuple(color.getValue()) == (0.25, 0.5, 0.75)
        graph.load_graph_from_mx_file(str(saved_path))

    untagged = make_material()
    untagged.getNode("Texture").getInput("file").removeAttribute("colorspace")
    graph.load_graph_from_mx_doc(untagged)
    saved = graph.get_current_mx_graph_doc()
    assert not saved.hasColorSpace()
    parent = saved.getNodeGraph("NG_main") or saved
    texture = parent.getNode("Texture")
    assert not texture.hasColorSpace()
    assert not texture.getInput("file").hasColorSpace()
    assert texture.getInput("file").getActiveColorSpace() == ""


@pytest.mark.parametrize("ng_abstraction", [False, True])
def test_multiple_named_outputs_remain_connected(
    quiltix_instance, tmp_path, monkeypatch, ng_abstraction
):
    monkeypatch.setenv("PXR_MTLX_PLUGIN_SEARCH_PATHS", "")
    graph = quiltix_instance.qx_node_graph
    quiltix_instance.act_ng_abstraction.setChecked(ng_abstraction)
    doc = mx.createDocument()
    image = doc.addNode("gltf_colorimage", "Texture", "multioutput")
    color = image.addOutput("outcolor", "color3")
    alpha = image.addOutput("outa", "float")
    shader = doc.addNode("standard_surface", "Shader", "surfaceshader")
    shader.addInput("base_color", "color3").setConnectedOutput(color)
    shader.addInput("base", "float").setConnectedOutput(alpha)
    material = doc.addMaterialNode("Material")
    material.addInput("surfaceshader", "surfaceshader").setConnectedNode(shader)
    source_path = tmp_path / "source.mtlx"
    saved_path = tmp_path / "saved.mtlx"
    mx.writeToXmlFile(doc, str(source_path))

    assert graph.validate_mtlx_doc(doc)[0]
    graph.load_graph_from_mx_file(str(source_path))
    graph.save_graph_as_mx_file(str(saved_path))
    for pass_number in range(2):
        saved = read_document(saved_path)
        shader = saved.getNode("Shader")
        for input_name, output_name in (("base_color", "outcolor"), ("base", "outa")):
            output = shader.getInput(input_name).getConnectedOutput()
            if ng_abstraction:
                assert output.getParent().getName() == "NG_main"
                assert output.getOutputString() == output_name
                assert output.getConnectedNode().getName() == "Texture"
            else:
                assert output.getName() == output_name
                assert output.getParent().getName() == "Texture"
        assert graph.validate_mtlx_doc(saved)[0]
        if pass_number == 0:
            graph.load_graph_from_mx_file(str(saved_path))
            graph.save_graph_as_mx_file(str(saved_path))


@pytest.mark.parametrize(
    ("contents", "error"),
    [(None, mx.ExceptionFileMissing), ("<materialx><invalid></materialx>", mx.ExceptionParseError)],
)
def test_invalid_file_does_not_replace_current_graph(
    quiltix_instance, tmp_path, monkeypatch, contents, error
):
    monkeypatch.setenv("PXR_MTLX_PLUGIN_SEARCH_PATHS", "")
    graph = quiltix_instance.qx_node_graph
    source_path = tmp_path / "source.mtlx"
    mx.writeToXmlFile(make_material(), str(source_path))
    graph.load_graph_from_mx_file(str(source_path))
    before = mx.writeToXmlString(graph.get_current_mx_graph_doc())
    invalid_path = tmp_path / "invalid.mtlx"
    if contents is not None:
        invalid_path.write_text(contents, encoding="utf-8")

    with pytest.raises(error):
        graph.load_graph_from_mx_file(str(invalid_path))

    assert mx.writeToXmlString(graph.get_current_mx_graph_doc()) == before
    assert not graph._block_save
    recovered_path = tmp_path / "recovered.mtlx"
    graph.save_graph_as_mx_file(str(recovered_path))
    assert graph.validate_mtlx_doc(read_document(recovered_path))[0]


def test_invalid_xml_data_reports_error_without_replacing_graph(
    quiltix_instance, tmp_path, monkeypatch
):
    monkeypatch.setenv("PXR_MTLX_PLUGIN_SEARCH_PATHS", "")
    graph = quiltix_instance.qx_node_graph
    source_path = tmp_path / "source.mtlx"
    mx.writeToXmlFile(make_material(), str(source_path))
    graph.load_graph_from_mx_file(str(source_path))
    before = mx.writeToXmlString(graph.get_current_mx_graph_doc())
    warnings = []
    monkeypatch.setattr(QtWidgets.QMessageBox, "warning", lambda *args: warnings.append(args))

    graph.load_graph_from_mx_data("<materialx><invalid></materialx>")

    assert len(warnings) == 1
    assert "Failed to load XML data" in warnings[0][2]
    assert mx.writeToXmlString(graph.get_current_mx_graph_doc()) == before
    assert not graph._block_save


def test_block_save_restores_state_after_nested_exception(qtbot):
    from QuiltiX.qx_nodegraph import QxNodeGraph

    graph = QxNodeGraph()
    with pytest.raises(RuntimeError), graph.block_save():
        raise RuntimeError("load failed")
    assert not graph._block_save

    with graph.block_save():
        with graph.block_save():
            pass
        assert graph._block_save
        with pytest.raises(RuntimeError), graph.block_save():
            raise RuntimeError("load failed")
        assert graph._block_save
    assert not graph._block_save
