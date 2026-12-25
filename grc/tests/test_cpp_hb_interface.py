# Copyright 2026 Free Software Foundation, Inc.
#
# This file is part of GNU Radio
#
# SPDX-License-Identifier: GPL-3.0-or-later
#

from os import path
from pathlib import Path

import pytest
from gnuradio import gr

from grc.core.io import yaml
from grc.core.platform import Platform
from grc.tests.cpp_harness import CaseSpec, CppVerificationHarness, detect_toolchain

ROOT = path.normpath(path.join(path.dirname(__file__), '..', '..'))
FIXTURES = path.join(path.dirname(__file__), 'resources', 'cpp_harness')


def _make_platform(block_paths):
    platform = Platform(
        name='cpp_hb_iface_test',
        prefs=None,
        version=gr.version(),
        install_prefix=gr.prefix(),
    )
    platform.build_library(block_paths)
    return platform


def test_cpp_hb_nogui_header_yml_and_consumer_agree(tmp_path):
    base_blocks = [
        path.join(ROOT, 'grc', 'blocks'),
        path.join(ROOT, 'gr-blocks', 'grc'),
        path.join(ROOT, 'gr-analog', 'grc'),
    ]
    hier_dir = tmp_path / 'hier'
    hier_dir.mkdir()
    consumer_dir = tmp_path / 'consumer'
    consumer_dir.mkdir()

    # Generate unparameterized C++ hier block.
    hb_platform = _make_platform(base_blocks)
    hb_fg = hb_platform.make_flow_graph(path.join(FIXTURES, 'harness_hb_nogui_copy.grc'))
    hb_fg.rewrite()
    hb_fg.validate()
    assert hb_fg.is_valid(), hb_fg.get_error_messages()
    hb_platform.Generator(hb_fg, str(hier_dir)).write()

    hpp_text = (hier_dir / 'harness_hb_nogui_copy' / 'harness_hb_nogui_copy.hpp').read_text(
        encoding='utf-8'
    )
    yml_data = yaml.safe_load(
        (hier_dir / 'harness_hb_nogui_copy.block.yml').read_text(encoding='utf-8')
    )

    # Header follows GNU Radio's ClassName::sptr / ClassName::make() convention.
    assert 'class harness_hb_nogui_copy : public hier_block2' in hpp_text
    assert 'typedef std::shared_ptr<harness_hb_nogui_copy> sptr;' in hpp_text
    assert 'static sptr make();' in hpp_text
    assert 'harness_hb_nogui_copy::make()' in hpp_text

    # Generated .block.yml matches the header exactly.
    cpp_tpl = yml_data['cpp_templates']
    assert cpp_tpl['declarations'] == 'harness_hb_nogui_copy::sptr ${id};'
    assert cpp_tpl['make'] == 'this->${id} = harness_hb_nogui_copy::make();'
    assert '_sptr' not in cpp_tpl['declarations']
    assert 'make_harness_hb_nogui_copy' not in cpp_tpl['make']

    # Parent flowgraph consumes the generated .block.yml consistently.
    consumer_platform = _make_platform(base_blocks + [str(hier_dir)])
    consumer_fg = consumer_platform.make_flow_graph(path.join(FIXTURES, 'harness_hb_consumer.grc'))
    consumer_fg.rewrite()
    consumer_fg.validate()
    assert consumer_fg.is_valid(), consumer_fg.get_error_messages()
    consumer_platform.Generator(consumer_fg, str(consumer_dir)).write()

    c_hpp = (consumer_dir / 'harness_hb_consumer' / 'harness_hb_consumer.hpp').read_text(
        encoding='utf-8'
    )
    c_cpp = (consumer_dir / 'harness_hb_consumer' / 'harness_hb_consumer.cpp').read_text(
        encoding='utf-8'
    )
    assert 'harness_hb_nogui_copy::sptr harness_hb_nogui_copy_0;' in c_hpp
    assert 'this->harness_hb_nogui_copy_0 = harness_hb_nogui_copy::make();' in c_cpp


def test_cpp_hb_nogui_parameterized_header_yml_and_consumer(tmp_path):
    base_blocks = [
        path.join(ROOT, 'grc', 'blocks'),
        path.join(ROOT, 'gr-blocks', 'grc'),
        path.join(ROOT, 'gr-analog', 'grc'),
    ]
    hier_dir = tmp_path / 'hier'
    hier_dir.mkdir()
    consumer_dir = tmp_path / 'consumer'
    consumer_dir.mkdir()

    hb_platform = _make_platform(base_blocks)
    hb_fg = hb_platform.make_flow_graph(path.join(FIXTURES, 'harness_hb_nogui_param.grc'))
    hb_fg.rewrite()
    hb_fg.validate()
    assert hb_fg.is_valid(), hb_fg.get_error_messages()
    hb_platform.Generator(hb_fg, str(hier_dir)).write()

    hpp_text = (hier_dir / 'harness_hb_nogui_param' / 'harness_hb_nogui_param.hpp').read_text(
        encoding='utf-8'
    )
    yml_data = yaml.safe_load(
        (hier_dir / 'harness_hb_nogui_param.block.yml').read_text(encoding='utf-8')
    )

    # Includes, typed member defaults (no bogus quoting of numeric defaults).
    assert '#include <string>' in hpp_text
    assert 'double gain = 2.5;' in hpp_text
    assert 'double gain = "2.5";' not in hpp_text
    assert 'std::string tag = "default_tag";' in hpp_text

    # Canonical class API: sptr, defaulted make declaration, ctor, member initializers.
    assert 'typedef std::shared_ptr<harness_hb_nogui_param> sptr;' in hpp_text
    assert (
        'static sptr make(double gain = 2.5, std::string tag = "default_tag");' in hpp_text
    )
    assert 'harness_hb_nogui_param(double gain, std::string tag);' in hpp_text
    assert 'gain(gain)' in hpp_text
    assert 'tag(tag)' in hpp_text
    assert 'harness_hb_nogui_param::make(double gain, std::string tag)' in hpp_text

    # Generated .block.yml uses positional C++ ::make() and ::sptr (no Python kwargs).
    cpp_tpl = yml_data['cpp_templates']
    assert cpp_tpl['declarations'] == 'harness_hb_nogui_param::sptr ${id};'
    assert cpp_tpl['make'] == 'this->${id} = harness_hb_nogui_param::make(${ gain }, ${ tag });'
    assert 'gain=${' not in cpp_tpl['make']

    # Parent flowgraph consumes generated .block.yml cleanly.
    consumer_platform = _make_platform(base_blocks + [str(hier_dir)])
    consumer_fg = consumer_platform.make_flow_graph(
        path.join(FIXTURES, 'harness_hb_param_consumer.grc')
    )
    consumer_fg.rewrite()
    consumer_fg.validate()
    assert consumer_fg.is_valid(), consumer_fg.get_error_messages()
    consumer_platform.Generator(consumer_fg, str(consumer_dir)).write()

    c_hpp = (consumer_dir / 'harness_hb_param_consumer' / 'harness_hb_param_consumer.hpp').read_text(
        encoding='utf-8'
    )
    c_cpp = (consumer_dir / 'harness_hb_param_consumer' / 'harness_hb_param_consumer.cpp').read_text(
        encoding='utf-8'
    )
    assert 'harness_hb_nogui_param::sptr harness_hb_nogui_param_0;' in c_hpp
    assert (
        'this->harness_hb_nogui_param_0 = harness_hb_nogui_param::make(3.5, "custom_tag");'
        in c_cpp
    )


def test_cpp_hb_nogui_parameter_types_int_long_complex(tmp_path):
    grc_file = tmp_path / 'hb_typed_params.grc'
    grc_file.write_text(
        """options:
  parameters:
    category: '[GRC Hier Blocks]'
    gen_cmake: 'On'
    gen_linking: dynamic
    generate_options: hb
    id: hb_typed_params
    output_language: cpp
    title: HB Typed Params
  states:
    coordinate: [8, 8]
    state: enabled
blocks:
- name: n_int
  id: parameter
  parameters:
    hide: none
    label: N Int
    short_id: ''
    type: intx
    value: '42'
  states:
    coordinate: [200, 12]
    state: enabled
- name: n_long
  id: parameter
  parameters:
    hide: none
    label: N Long
    short_id: ''
    type: long
    value: '7'
  states:
    coordinate: [340, 12]
    state: enabled
- name: c_val
  id: parameter
  parameters:
    hide: none
    label: C Val
    short_id: ''
    type: complex
    value: '(1+2j)'
  states:
    coordinate: [480, 12]
    state: enabled
connections: []
metadata:
  file_format: 1
""",
        encoding='utf-8',
    )
    platform = _make_platform([
        path.join(ROOT, 'grc', 'blocks'),
        path.join(ROOT, 'gr-blocks', 'grc'),
    ])
    fg = platform.make_flow_graph(str(grc_file))
    fg.rewrite()
    fg.validate()
    assert fg.is_valid(), fg.get_error_messages()

    gen = platform.Generator(fg, str(tmp_path))
    gen.write()
    hpp_text = (tmp_path / 'hb_typed_params' / 'hb_typed_params.hpp').read_text(encoding='utf-8')
    assert '#include <gnuradio/gr_complex.h>' in hpp_text
    assert 'long n_int = 42;' in hpp_text
    assert 'long n_long = 7;' in hpp_text
    assert 'gr_complex c_val = {1.0, 2.0};' in hpp_text
    assert 'n_int(n_int)' in hpp_text
    assert 'n_long(n_long)' in hpp_text
    assert 'c_val(c_val)' in hpp_text


def test_cpp_hb_nogui_io_signatures_zero_single_and_multiport_vector(tmp_path):
    base_blocks = [
        path.join(ROOT, 'grc', 'blocks'),
        path.join(ROOT, 'gr-blocks', 'grc'),
        path.join(ROOT, 'gr-analog', 'grc'),
    ]
    platform = _make_platform(base_blocks)

    # Zero-port signature (existing fixture).
    zero_fg = platform.make_flow_graph(
        path.join(path.dirname(__file__), 'resources', 'test_cpp_hb_nogui_workflow.grc')
    )
    zero_fg.rewrite()
    zero_fg.validate()
    assert zero_fg.is_valid(), zero_fg.get_error_messages()
    zero_dir = tmp_path / 'zero'
    zero_dir.mkdir()
    platform.Generator(zero_fg, str(zero_dir)).write()
    zero_hpp = (
        zero_dir / 'test_cpp_hb_nogui_workflow' / 'test_cpp_hb_nogui_workflow.hpp'
    ).read_text(encoding='utf-8')
    assert zero_hpp.count('gr::io_signature::make(0, 0, 0)') == 2

    # Single-port signature (M3A fixture).
    one_fg = platform.make_flow_graph(path.join(FIXTURES, 'harness_hb_nogui_copy.grc'))
    one_fg.rewrite()
    one_fg.validate()
    assert one_fg.is_valid(), one_fg.get_error_messages()
    one_dir = tmp_path / 'one'
    one_dir.mkdir()
    platform.Generator(one_fg, str(one_dir)).write()
    one_hpp = (
        one_dir / 'harness_hb_nogui_copy' / 'harness_hb_nogui_copy.hpp'
    ).read_text(encoding='utf-8')
    assert one_hpp.count('gr::io_signature::make(1, 1, sizeof(gr_complex)*1)') == 2

    # Multi-port mixed item size + vector port signature.
    multi_fg = platform.make_flow_graph(path.join(FIXTURES, 'harness_hb_nogui_multiport.grc'))
    multi_fg.rewrite()
    multi_fg.validate()
    assert multi_fg.is_valid(), multi_fg.get_error_messages()
    multi_dir = tmp_path / 'multi'
    multi_dir.mkdir()
    platform.Generator(multi_fg, str(multi_dir)).write()
    multi_hpp = (
        multi_dir / 'harness_hb_nogui_multiport' / 'harness_hb_nogui_multiport.hpp'
    ).read_text(encoding='utf-8')
    expected = 'gr::io_signature::make(2, 2, {sizeof(gr_complex)*1, sizeof(float)*4})'
    assert multi_hpp.count(expected) == 2
    assert 'io_signaturev' not in multi_hpp
    assert 'sizeof(gr_complex)*1, sizeof(float)*4' in multi_hpp
    assert 'hier_block2::connect(self(), 0, this->blocks_copy_c, 0);' in multi_hpp
    assert 'hier_block2::connect(self(), 1, this->blocks_copy_fv, 0);' in multi_hpp
    assert 'hier_block2::connect(this->blocks_copy_c, 0, self(), 0);' in multi_hpp
    assert 'hier_block2::connect(this->blocks_copy_fv, 0, self(), 1);' in multi_hpp


def test_cpp_hb_nogui_message_ports_header_yml_and_consumer(tmp_path):
    base_blocks = [
        path.join(ROOT, 'grc', 'blocks'),
        path.join(ROOT, 'gr-blocks', 'grc'),
    ]
    hier_dir = tmp_path / 'hier'
    hier_dir.mkdir()
    consumer_dir = tmp_path / 'consumer'
    consumer_dir.mkdir()

    hb_platform = _make_platform(base_blocks)
    hb_fg = hb_platform.make_flow_graph(path.join(FIXTURES, 'harness_hb_nogui_msg.grc'))
    hb_fg.rewrite()
    hb_fg.validate()
    assert hb_fg.is_valid(), hb_fg.get_error_messages()
    hb_platform.Generator(hb_fg, str(hier_dir)).write()

    hpp_text = (hier_dir / 'harness_hb_nogui_msg' / 'harness_hb_nogui_msg.hpp').read_text(
        encoding='utf-8'
    )
    yml_data = yaml.safe_load(
        (hier_dir / 'harness_hb_nogui_msg.block.yml').read_text(encoding='utf-8')
    )

    assert 'message_port_register_hier_in(pmt::mp("msg_in"));' in hpp_text
    assert 'message_port_register_hier_out(pmt::mp("msg_out"));' in hpp_text
    assert 'hier_block2::msg_connect(self(), "msg_in", this->hb_debug, "print");' in hpp_text
    assert 'hier_block2::msg_connect(this->hb_probe, "rate", self(), "msg_out");' in hpp_text

    assert yml_data['inputs'] == [
        {'id': 'msg_in', 'label': 'msg_in', 'domain': 'message', 'dtype': 'message'}
    ]
    assert yml_data['outputs'] == [
        {'id': 'msg_out', 'label': 'msg_out', 'domain': 'message', 'dtype': 'message'}
    ]

    consumer_platform = _make_platform(base_blocks + [str(hier_dir)])
    consumer_fg = consumer_platform.make_flow_graph(
        path.join(FIXTURES, 'harness_hb_msg_consumer.grc')
    )
    consumer_fg.rewrite()
    consumer_fg.validate()
    assert consumer_fg.is_valid(), consumer_fg.get_error_messages()
    consumer_platform.Generator(consumer_fg, str(consumer_dir)).write()

    c_cpp = (consumer_dir / 'harness_hb_msg_consumer' / 'harness_hb_msg_consumer.cpp').read_text(
        encoding='utf-8'
    )
    assert (
        'this->tb->hier_block2::msg_connect(this->consumer_probe, "rate", this->hb_msg_0, "msg_in");'
        in c_cpp
    )
    assert (
        'this->tb->hier_block2::msg_connect(this->hb_msg_0, "msg_out", this->consumer_debug, "print");'
        in c_cpp
    )


def test_cpp_msg_port_with_digits_stays_quoted(tmp_path):
    grc_file = tmp_path / 'hb_msg_digits.grc'
    grc_file.write_text(
        """options:
  parameters:
    category: '[GRC Hier Blocks]'
    gen_cmake: 'On'
    gen_linking: dynamic
    generate_options: hb
    id: hb_msg_digits
    output_language: cpp
    title: HB Msg Digits
  states:
    coordinate: [8, 8]
    state: enabled
blocks:
- name: msg_in0
  id: pad_source
  parameters:
    label: msg_in0
    num_streams: '1'
    optional: 'False'
    type: message
    vlen: '1'
  states:
    coordinate: [160, 120]
    state: enabled
- name: dbg
  id: blocks_message_debug
  parameters:
    en_uvec: 'False'
    log_level: info
  states:
    coordinate: [400, 120]
    state: enabled
connections:
- [msg_in0, out, dbg, print]
metadata:
  file_format: 1
""",
        encoding='utf-8',
    )
    platform = _make_platform([
        path.join(ROOT, 'grc', 'blocks'),
        path.join(ROOT, 'gr-blocks', 'grc'),
    ])
    fg = platform.make_flow_graph(str(grc_file))
    fg.rewrite()
    fg.validate()
    assert fg.is_valid(), fg.get_error_messages()
    platform.Generator(fg, str(tmp_path)).write()
    hpp = (tmp_path / 'hb_msg_digits' / 'hb_msg_digits.hpp').read_text(encoding='utf-8')
    assert 'message_port_register_hier_in(pmt::mp("msg_in0"));' in hpp
    assert 'hier_block2::msg_connect(self(), "msg_in0", this->dbg, "print");' in hpp


def test_cpp_hb_nogui_multi_tu_consumer_links_and_runs(tmp_path):
    # Verify generated header marks every out-of-class definition inline.
    platform = _make_platform([
        path.join(ROOT, 'grc', 'blocks'),
        path.join(ROOT, 'gr-blocks', 'grc'),
    ])
    hb_fg = platform.make_flow_graph(path.join(FIXTURES, 'harness_hb_nogui_param.grc'))
    hb_fg.rewrite()
    hb_fg.validate()
    assert hb_fg.is_valid(), hb_fg.get_error_messages()
    hdr_dir = tmp_path / 'hdr'
    hdr_dir.mkdir()
    platform.Generator(hb_fg, str(hdr_dir)).write()
    hpp = (hdr_dir / 'harness_hb_nogui_param' / 'harness_hb_nogui_param.hpp').read_text(
        encoding='utf-8'
    )
    assert 'inline harness_hb_nogui_param::harness_hb_nogui_param (' in hpp
    assert 'inline harness_hb_nogui_param::~harness_hb_nogui_param ()' in hpp
    assert 'inline double harness_hb_nogui_param::get_gain () const' in hpp
    assert 'inline void harness_hb_nogui_param::set_gain (double gain)' in hpp
    assert 'inline std::string harness_hb_nogui_param::get_tag () const' in hpp
    assert 'inline void harness_hb_nogui_param::set_tag (std::string tag)' in hpp
    assert 'inline harness_hb_nogui_param::sptr\nharness_hb_nogui_param::make(' in hpp

    # Compile, link, and execute a 2-TU consumer through the M1 harness.
    tc = detect_toolchain()
    proj = tmp_path / 'multi_tu_consumer'
    proj.mkdir()
    (proj / 'CMakeLists.txt').write_text(
        'cmake_minimum_required(VERSION 3.16)\n'
        'project(multi_tu_consumer LANGUAGES CXX)\n'
        'set(CMAKE_CXX_STANDARD 17)\n'
        'find_package(Gnuradio COMPONENTS blocks)\n'
        'add_executable(multi_tu_consumer main.cpp helper.cpp)\n'
        'target_link_libraries(multi_tu_consumer gnuradio::gnuradio-blocks)\n',
        encoding='utf-8',
    )
    (proj / 'helper.cpp').write_text(
        '#include "harness_hb_nogui_param/harness_hb_nogui_param.hpp"\n'
        'harness_hb_nogui_param::sptr make_from_helper() {\n'
        '    auto hb = harness_hb_nogui_param::make(2.0, "helper");\n'
        '    hb->set_gain(4.0);\n'
        '    return hb;\n'
        '}\n',
        encoding='utf-8',
    )
    (proj / 'main.cpp').write_text(
        '#include <iostream>\n'
        '#include "harness_hb_nogui_param/harness_hb_nogui_param.hpp"\n'
        'harness_hb_nogui_param::sptr make_from_helper();\n'
        'int main() {\n'
        '    auto a = harness_hb_nogui_param::make(3.0, "main");\n'
        '    auto b = make_from_helper();\n'
        '    std::cout << a->get_gain() << "," << b->get_gain() << "\\n";\n'
        '    return (a->get_gain() == 3.0 && b->get_gain() == 4.0) ? 0 : 1;\n'
        '}\n',
        encoding='utf-8',
    )
    harness = CppVerificationHarness(toolchain=tc)
    result = harness.run_case(CaseSpec(
        name='multi_tu_consumer',
        workflow='cpp_hb_nogui',
        project_dir=proj,
        hier_block_specs=(CaseSpec(
            name='harness_hb_nogui_param',
            workflow='cpp_hb_nogui',
            grc_path=Path(FIXTURES) / 'harness_hb_nogui_param.grc',
        ),),
        execute=True,
        expected_output_substring='3,4',
    ))
    if result.status == 'skipped':
        pytest.skip(result.skip_reason)
    assert result.status == 'passed', (result.failed_stage, [s.summary for s in result.stages])
    assert [s.stage for s in result.stages] == [
        'generate_hier:harness_hb_nogui_param', 'configure', 'build', 'run',
    ]
