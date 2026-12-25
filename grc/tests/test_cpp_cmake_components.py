# Copyright 2026 Free Software Foundation, Inc.
#
# This file is part of GNU Radio
#
# SPDX-License-Identifier: GPL-3.0-or-later
#

import re
from os import path
from types import SimpleNamespace

import pytest
from gnuradio import gr
from mako.template import Template

from grc.core.Config import Config
from grc.core.platform import Platform
from grc.workflows.common import gnuradio_components_from_links

ROOT = path.normpath(path.join(path.dirname(__file__), '..', '..'))
WORKFLOWS_DIR = path.join(ROOT, 'grc', 'workflows')


def _extract_components(cmake_text: str) -> list[str]:
    match = re.search(r'find_package\(Gnuradio(?:\s+"[^"]+")?\s+COMPONENTS\s*([^)]*)\)', cmake_text)
    if not match:
        return []
    return [tok.strip() for tok in match.group(1).split() if tok.strip()]


def _extract_linked_gr_components(cmake_text: str) -> set[str]:
    match = re.search(r'target_link_libraries\([^)]+\)', cmake_text)
    assert match is not None
    return set(re.findall(r'(?:gnuradio::)?gnuradio-([A-Za-z0-9_-]+)', match.group(0)))


def test_gnuradio_components_from_links_handles_empty_minimal_and_non_gr():
    assert gnuradio_components_from_links([]) == []
    assert gnuradio_components_from_links(['', None]) == []
    assert gnuradio_components_from_links([], default_components=('blocks',)) == ['blocks']
    assert gnuradio_components_from_links(
        ['gnuradio::gnuradio-analog', 'gnuradio-filter', 'Boost::filesystem', 'custom::lib'],
        default_components=('blocks',),
    ) == ['analog', 'blocks', 'filter']
    assert gnuradio_components_from_links(
        ['gnuradio::gnuradio-qtgui', 'gnuradio::gnuradio-video-sdl'],
        default_components=('blocks', 'qtgui'),
    ) == ['blocks', 'qtgui', 'video-sdl']


@pytest.mark.parametrize('workflow,rel_template', [
    ('cpp_nogui', path.join('cpp_nogui', 'CMakeLists.txt.mako')),
    ('cpp_qt_gui', path.join('cpp_qt_gui', 'CMakeLists.txt.mako')),
    ('cpp_hb_nogui', path.join('cpp_hb_nogui', 'CMakeLists.txt.mako')),
])
def test_cmake_template_empty_components_and_non_gr_links(workflow, rel_template):
    cfg = Config(version='v3.10.12.0', install_prefix='/usr')
    fg = SimpleNamespace(
        get_option=lambda key: {
            'id': f'empty_{workflow}',
            'author': '',
            'description': '',
            'gen_linking': 'dynamic',
        }.get(key, ''),
    )
    rendered = Template(filename=path.join(WORKFLOWS_DIR, rel_template)).render(
        title='Empty',
        flow_graph=fg,
        config=cfg,
        cmake_tuples=[],
        packages=['CustomPkg'],
        parameters=[],
        links=['CustomPkg::custom_lib'],
        components=[],
    )
    assert 'find_package(Gnuradio "3.10")' in rendered
    assert 'COMPONENTS' not in rendered
    assert 'find_package(CustomPkg)' in rendered
    assert 'CustomPkg::custom_lib' in rendered


@pytest.mark.parametrize('fixture_rel,expected_components', [
    (path.join('resources', 'cpp_harness', 'harness_nogui_head_null.grc'), ['blocks']),
    (path.join('resources', 'test_cpp_qt_gui_workflow.grc'), ['analog', 'blocks', 'qtgui']),
])
def test_generated_cmake_components_match_linked_targets(tmp_path, fixture_rel, expected_components):
    platform = Platform(
        name='cmake_comp_test',
        prefs=None,
        version=gr.version(),
        install_prefix=gr.prefix(),
    )
    platform.build_library([
        path.join(ROOT, 'grc', 'blocks'),
        path.join(ROOT, 'gr-blocks', 'grc'),
        path.join(ROOT, 'gr-analog', 'grc'),
        path.join(ROOT, 'gr-qtgui', 'grc'),
    ])
    fg = platform.make_flow_graph(path.join(path.dirname(__file__), fixture_rel))
    fg.rewrite()
    fg.validate()
    assert fg.is_valid(), fg.get_error_messages()

    gen = platform.Generator(fg, str(tmp_path))
    gen.write()
    cmake_path = tmp_path / fg.get_option('id') / 'CMakeLists.txt'
    cmake_text = cmake_path.read_text(encoding='utf-8')

    requested = _extract_components(cmake_text)
    linked = _extract_linked_gr_components(cmake_text)
    assert requested == expected_components
    assert linked <= set(requested)


def test_cpp_nogui_requests_cxx17_for_throttle2(tmp_path):
    platform = Platform(
        name='cmake_cxx_test',
        prefs=None,
        version=gr.version(),
        install_prefix=gr.prefix(),
    )
    platform.build_library([
        path.join(ROOT, 'grc', 'blocks'),
        path.join(ROOT, 'gr-blocks', 'grc'),
        path.join(ROOT, 'gr-analog', 'grc'),
    ])
    fg = platform.make_flow_graph(
        path.join(path.dirname(__file__), 'resources', 'test_cpp_nogui_workflow.grc')
    )
    fg.rewrite()
    fg.validate()
    assert fg.is_valid(), fg.get_error_messages()

    platform.Generator(fg, str(tmp_path)).write()
    cmake_text = (tmp_path / 'test_cpp_nogui_workflow' / 'CMakeLists.txt').read_text(
        encoding='utf-8'
    )
    hpp_text = (tmp_path / 'test_cpp_nogui_workflow' / 'test_cpp_nogui_workflow.hpp').read_text(
        encoding='utf-8'
    )
    assert 'std::string_view' in hpp_text
    assert 'set(CMAKE_CXX_STANDARD 17)' in cmake_text
    assert 'set(CMAKE_CXX_STANDARD 14)' not in cmake_text


def test_cpp_qt_gui_links_qtgui_exactly_once(tmp_path):
    platform = Platform(
        name='cmake_qt_dedup_test',
        prefs=None,
        version=gr.version(),
        install_prefix=gr.prefix(),
    )
    platform.build_library([
        path.join(ROOT, 'grc', 'blocks'),
        path.join(ROOT, 'gr-blocks', 'grc'),
        path.join(ROOT, 'gr-analog', 'grc'),
        path.join(ROOT, 'gr-qtgui', 'grc'),
    ])
    fg = platform.make_flow_graph(
        path.join(path.dirname(__file__), 'resources', 'test_cpp_qt_gui_workflow.grc')
    )
    fg.rewrite()
    fg.validate()
    assert fg.is_valid(), fg.get_error_messages()

    platform.Generator(fg, str(tmp_path)).write()
    cmake_text = (tmp_path / 'test_cpp_qt_gui_workflow' / 'CMakeLists.txt').read_text(
        encoding='utf-8'
    )
    assert 'find_package(Qt6Widgets REQUIRED)' in cmake_text
    match = re.search(r'target_link_libraries\([^)]+\)', cmake_text)
    assert match is not None
    targets = [line.strip() for line in match.group(0).splitlines()[1:-1] if line.strip()]
    assert targets.count('gnuradio::gnuradio-qtgui') == 1
    assert targets.count('gnuradio::gnuradio-blocks') == 1
    assert targets.count('gnuradio::gnuradio-analog') == 1
