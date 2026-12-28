def test_graph_editing_and_undo_redo(quiltix_instance):
    graph = quiltix_instance.qx_node_graph
    with graph.block_save():
        shader = graph.create_node("Pbr.Standard_surface", name="Shader")
        material = graph.create_node("Material.Surfacematerial", name="Material")
        shader.set_property("base", 0.25)
        material.get_input("surfaceshader").connect_to(shader.get_output("out"))

    assert shader.get_property("base") == 0.25
    assert material.get_input("surfaceshader").connected_ports() == [shader.get_output("out")]
    stack = graph.undo_stack()
    stack.undo()
    assert not material.get_input("surfaceshader").connected_ports()
    stack.redo()
    assert material.get_input("surfaceshader").connected_ports() == [shader.get_output("out")]

    shader.set_property("base", 0.75)
    assert shader.get_property("base") == 0.75
    stack.undo()
    assert shader.get_property("base") == 0.25
    stack.redo()
    assert shader.get_property("base") == 0.75

    graph.delete_nodes([shader])
    assert graph.get_node_by_name("Shader") is None
    assert not material.get_input("surfaceshader").connected_ports()
    stack.undo()
    assert graph.get_node_by_name("Shader") is shader
    assert material.get_input("surfaceshader").connected_ports() == [shader.get_output("out")]
    stack.redo()
    assert graph.get_node_by_name("Shader") is None
