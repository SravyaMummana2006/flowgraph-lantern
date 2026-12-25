# Copyright 2026 Free Software Foundation, Inc.
#
# This file is part of GNU Radio
#
# SPDX-License-Identifier: GPL-3.0-or-later
#

from os import path

from gnuradio import gr

from grc.core.platform import Platform

ROOT = path.normpath(path.join(path.dirname(__file__), '..', '..'))
BUS_FIXTURE = path.join(path.dirname(__file__), 'resources', 'cpp_harness', 'harness_cpp_bus_ports.grc')


def _make_platform():
    platform = Platform(
        name='cpp_bus_test',
        prefs=None,
        version=gr.version(),
        install_prefix=gr.prefix(),
    )
    platform.build_library([
        path.join(ROOT, 'grc', 'blocks'),
        path.join(ROOT, 'gr-blocks', 'grc'),
    ])
    return platform


def test_cpp_bus_ports_mismatched_indices_expand_correctly(tmp_path):
    platform = _make_platform()
    fg = platform.make_flow_graph(BUS_FIXTURE)
    fg.rewrite()
    fg.validate()
    assert fg.is_valid(), fg.get_error_messages()

    platform.Generator(fg, str(tmp_path)).write()
    cpp_text = (tmp_path / 'harness_cpp_bus_ports' / 'harness_cpp_bus_ports.cpp').read_text(
        encoding='utf-8'
    )
    assert 'this->tb->hier_block2::connect(this->src_0, 0, this->ilv_a, 0);' in cpp_text
    assert 'this->tb->hier_block2::connect(this->src_0, 1, this->ilv_a, 1);' in cpp_text
    assert 'this->tb->hier_block2::connect(this->src_0, 2, this->ilv_b, 0);' in cpp_text
    assert 'this->tb->hier_block2::connect(this->src_0, 3, this->ilv_b, 1);' in cpp_text
    assert 'this->ilv_b, 2' not in cpp_text
    assert 'this->ilv_b, 3' not in cpp_text


def test_cpp_bus_ports_prevents_silent_miswire_on_larger_sink(tmp_path):
    grc_file = tmp_path / 'bus_miswire.grc'
    grc_file.write_text(
        """options:
  parameters:
    gen_cmake: 'On'
    gen_linking: dynamic
    generate_options: no_gui
    id: bus_miswire
    output_language: cpp
    run_options: run
    title: Bus Miswire
  states:
    coordinate: [8, 8]
    state: enabled
blocks:
- name: src_0
  id: blocks_null_source
  parameters:
    bus_structure_source: '[[0, 1], [2, 3]]'
    num_outputs: '4'
    type: float
    vlen: '1'
  states:
    bus_source: true
    coordinate: [140, 140]
    state: enabled
- name: snk_0
  id: blocks_null_sink
  parameters:
    bus_structure_sink: '[[0, 1], [2, 3]]'
    num_inputs: '4'
    type: float
    vlen: '1'
  states:
    bus_sink: true
    coordinate: [420, 140]
    state: enabled
connections:
- [src_0, '4', snk_0, '5']
- [src_0, '5', snk_0, '4']
metadata:
  file_format: 1
""",
        encoding='utf-8',
    )
    platform = _make_platform()
    fg = platform.make_flow_graph(str(grc_file))
    fg.rewrite()
    fg.validate()
    assert fg.is_valid(), fg.get_error_messages()

    platform.Generator(fg, str(tmp_path)).write()
    cpp_text = (tmp_path / 'bus_miswire' / 'bus_miswire.cpp').read_text(encoding='utf-8')
    # Crossed buses: src[0,1] -> snk[2,3] and src[2,3] -> snk[0,1]
    assert 'this->tb->hier_block2::connect(this->src_0, 0, this->snk_0, 2);' in cpp_text
    assert 'this->tb->hier_block2::connect(this->src_0, 1, this->snk_0, 3);' in cpp_text
    assert 'this->tb->hier_block2::connect(this->src_0, 2, this->snk_0, 0);' in cpp_text
    assert 'this->tb->hier_block2::connect(this->src_0, 3, this->snk_0, 1);' in cpp_text


def test_cpp_bus_ports_match_python_port_mapping(tmp_path):
    platform = _make_platform()
    fg_cpp = platform.make_flow_graph(BUS_FIXTURE)
    fg_cpp.rewrite()
    fg_cpp.validate()
    cpp_dir = tmp_path / 'cpp'
    cpp_dir.mkdir()
    platform.Generator(fg_cpp, str(cpp_dir)).write()
    cpp_text = (cpp_dir / 'harness_cpp_bus_ports' / 'harness_cpp_bus_ports.cpp').read_text(
        encoding='utf-8'
    )

    fg_py = platform.make_flow_graph(BUS_FIXTURE)
    fg_py.options_block.params['output_language'].set_value('python')
    fg_py.rewrite()
    fg_py.validate()
    py_dir = tmp_path / 'py'
    py_dir.mkdir()
    platform.Generator(fg_py, str(py_dir)).write()
    py_text = (py_dir / 'harness_cpp_bus_ports.py').read_text(encoding='utf-8')

    for src_port, dst_block, dst_port in ((0, 'ilv_a', 0), (1, 'ilv_a', 1), (2, 'ilv_b', 0), (3, 'ilv_b', 1)):
        assert f'self.connect((self.src_0, {src_port}), (self.{dst_block}, {dst_port}))' in py_text
        assert f'this->tb->hier_block2::connect(this->src_0, {src_port}, this->{dst_block}, {dst_port});' in cpp_text
