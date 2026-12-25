# Copyright 2026 Free Software Foundation, Inc.
#
# This file is part of GNU Radio
#
# SPDX-License-Identifier: GPL-3.0-or-later
#

from os import path
from types import SimpleNamespace

import pytest
from mako.template import Template

from grc.core.Config import Config

WORKFLOWS_DIR = path.normpath(
    path.join(path.dirname(__file__), '..', 'workflows')
)
ACTIVE_CPP_CMAKE_TEMPLATES = [
    ('cpp_nogui', path.join(WORKFLOWS_DIR, 'cpp_nogui', 'CMakeLists.txt.mako')),
    ('cpp_qt_gui', path.join(WORKFLOWS_DIR, 'cpp_qt_gui', 'CMakeLists.txt.mako')),
    ('cpp_hb_nogui', path.join(WORKFLOWS_DIR, 'cpp_hb_nogui', 'CMakeLists.txt.mako')),
]


@pytest.mark.parametrize('version,version_parts,expected_cmake_version', [
    ('v3.10.12.0', None, '3.10'),
    ('3.10.12.0', None, '3.10'),
    ('3.11.0-git', None, '3.11'),
    ('v3.11.0.0git-12-gabcdef', None, '3.11'),
    ('gce7ce9da0', None, ''),
    ('ce7ce9da0', None, ''),
    ('gce7ce9da0', ('3', '11', '0'), '3.11'),
    ('gce7ce9da0', (3, 11, 0), '3.11'),
    ('gce7ce9da0', ('ce7ce9da0',), ''),
    ('0.0.0', None, ''),
    ('0.0.0', ('0', '0', '0'), ''),
    ('', None, ''),
    (None, None, ''),
])
def test_config_cmake_version(version, version_parts, expected_cmake_version):
    cfg = Config(version=version, install_prefix='/usr', version_parts=version_parts)
    assert cfg.cmake_version == expected_cmake_version


@pytest.mark.parametrize('workflow,template_path', ACTIVE_CPP_CMAKE_TEMPLATES)
@pytest.mark.parametrize('version,version_parts,expected_line', [
    ('v3.10.12.0', None, 'find_package(Gnuradio "3.10" COMPONENTS'),
    ('3.10.12.0', None, 'find_package(Gnuradio "3.10" COMPONENTS'),
    ('gce7ce9da0', None, 'find_package(Gnuradio COMPONENTS'),
    ('gce7ce9da0', ('3', '11', '0'), 'find_package(Gnuradio "3.11" COMPONENTS'),
    ('0.0.0', None, 'find_package(Gnuradio COMPONENTS'),
    ('', None, 'find_package(Gnuradio COMPONENTS'),
])
def test_cmake_template_find_package_version(
    workflow, template_path, version, version_parts, expected_line,
):
    cfg = Config(version=version, install_prefix='/usr', version_parts=version_parts)
    fg = SimpleNamespace(
        get_option=lambda key: {
            'id': f'sample_{workflow}',
            'author': '',
            'description': '',
            'gen_linking': 'dynamic',
        }.get(key, ''),
    )
    rendered = Template(filename=template_path).render(
        title='Sample Flow Graph',
        flow_graph=fg,
        config=cfg,
        cmake_tuples=[],
        packages=[],
        parameters=[],
        links=[],
        components=['blocks'],
    )
    assert expected_line in rendered
    assert 'find_package(Gnuradio ""' not in rendered
    assert 'find_package(Gnuradio "ce7ce9da0"' not in rendered
    assert 'find_package(Gnuradio ".0"' not in rendered
