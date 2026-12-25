# Copyright 2026 Free Software Foundation, Inc.
#
# This file is part of GNU Radio
#
# SPDX-License-Identifier: GPL-3.0-or-later
#

import json
import os
import subprocess
from pathlib import Path

import pytest

from grc.tests import cpp_harness
from grc.tests.cpp_harness import (
    CaseSpec,
    CppVerificationHarness,
    ToolchainInfo,
    default_cases,
    detect_toolchain,
    run_command_stage,
)


def _write_cmake_project(root: Path, name: str, main_cpp: str, cmake_extra: str = '') -> Path:
    proj = root / name
    proj.mkdir(parents=True, exist_ok=True)
    (proj / 'CMakeLists.txt').write_text(
        f'cmake_minimum_required(VERSION 3.16)\n'
        f'project({name} LANGUAGES CXX)\n'
        f'set(CMAKE_CXX_STANDARD 17)\n'
        f'{cmake_extra}\n'
        f'add_executable({name} main.cpp)\n',
        encoding='utf-8',
    )
    (proj / 'main.cpp').write_text(main_cpp, encoding='utf-8')
    return proj


def _local_standalone_toolchain() -> ToolchainInfo:
    tc = detect_toolchain()
    if not tc.cmake or not tc.cxx:
        pytest.skip('cmake or C++ compiler not available')
    return tc


def test_raw_project_build_and_execute_success(tmp_path):
    tc = _local_standalone_toolchain()
    proj = _write_cmake_project(
        tmp_path,
        'hello_ok',
        '#include <iostream>\nint main() { std::cout << "HARNESS_OK\\n"; return 0; }\n',
    )
    harness = CppVerificationHarness(toolchain=tc)
    result = harness.run_case(CaseSpec(
        name='hello_ok',
        workflow='raw_project',
        project_dir=proj,
        execute=True,
        requires_gnuradio=False,
        expected_output_substring='HARNESS_OK',
    ))

    assert result.status == 'passed'
    assert result.failed_stage is None
    assert [s.stage for s in result.stages] == ['configure', 'build', 'run']
    assert all(s.ok and s.returncode == 0 and s.elapsed_s >= 0.0 for s in result.stages)
    assert 'HARNESS_OK' in result.stages[-1].stdout


def test_raw_project_detects_compilation_failure(tmp_path):
    tc = _local_standalone_toolchain()
    proj = _write_cmake_project(
        tmp_path,
        'broken_compile',
        'int main() { THIS_SYMBOL_DOES_NOT_EXIST = 1; return 0; }\n',
    )
    harness = CppVerificationHarness(toolchain=tc)
    result = harness.run_case(CaseSpec(
        name='broken_compile',
        workflow='raw_project',
        project_dir=proj,
        execute=True,
        requires_gnuradio=False,
    ))

    assert result.status == 'failed'
    assert result.failed_stage == 'build'
    assert [s.stage for s in result.stages] == ['configure', 'build']
    build_stage = result.stages[-1]
    assert build_stage.ok is False
    assert build_stage.timed_out is False
    assert build_stage.returncode != 0
    combined = build_stage.stderr + build_stage.stdout
    assert 'THIS_SYMBOL_DOES_NOT_EXIST' in combined
    assert 'error' in build_stage.summary.lower()


def test_raw_project_detects_configure_failure(tmp_path):
    tc = _local_standalone_toolchain()
    proj = tmp_path / 'broken_cmake'
    proj.mkdir()
    (proj / 'CMakeLists.txt').write_text(
        'cmake_minimum_required(VERSION 3.16)\n'
        'project(broken_cmake LANGUAGES CXX)\n'
        'find_package(DefinitelyNonExistentPkg REQUIRED)\n',
        encoding='utf-8',
    )
    harness = CppVerificationHarness(toolchain=tc)
    result = harness.run_case(CaseSpec(
        name='broken_cmake',
        workflow='raw_project',
        project_dir=proj,
        requires_gnuradio=False,
    ))

    assert result.status == 'failed'
    assert result.failed_stage == 'configure'
    assert [s.stage for s in result.stages] == ['configure']
    assert 'CMake Error' in result.stages[0].summary


def test_raw_project_enforces_run_timeout(tmp_path):
    tc = _local_standalone_toolchain()
    proj = _write_cmake_project(
        tmp_path,
        'slow_run',
        '#include <chrono>\n#include <thread>\n'
        'int main() { std::this_thread::sleep_for(std::chrono::seconds(5)); return 0; }\n',
    )
    harness = CppVerificationHarness(toolchain=tc)
    result = harness.run_case(CaseSpec(
        name='slow_run',
        workflow='raw_project',
        project_dir=proj,
        execute=True,
        requires_gnuradio=False,
        run_timeout_s=0.3,
    ))

    assert result.status == 'failed'
    assert result.failed_stage == 'run'
    run_stage = result.stages[-1]
    assert run_stage.ok is False
    assert run_stage.timed_out is True
    assert run_stage.returncode is None
    assert 'Timed out' in run_stage.summary


@pytest.mark.parametrize('stage_name', ['configure', 'build'])
def test_command_stage_captures_timeout_and_partial_output(tmp_path, stage_name):
    def _timeout_runner(*_args, **_kwargs):
        raise subprocess.TimeoutExpired(
            cmd=['cmake'],
            timeout=1.5,
            output=b'partial stdout',
            stderr=b'partial stderr',
        )

    res = run_command_stage(
        stage_name,
        ['cmake', '--version'],
        cwd=tmp_path,
        env=os.environ.copy(),
        timeout_s=1.5,
        command_runner=_timeout_runner,
    )
    assert res.ok is False
    assert res.timed_out is True
    assert res.returncode is None
    assert res.stdout == 'partial stdout'
    assert res.stderr == 'partial stderr'
    assert 'Timed out after 1.5s' in res.summary


@pytest.mark.parametrize('tc,requires_qt,expected_missing', [
    (ToolchainInfo(None, '/usr/bin/g++', '/usr', True, True, True), False, 'cmake'),
    (ToolchainInfo('/usr/bin/cmake', None, '/usr', True, True, True), False, 'c++ compiler'),
    (ToolchainInfo('/usr/bin/cmake', '/usr/bin/g++', None, False, True, False), False, 'GnuradioConfig'),
    (ToolchainInfo('/usr/bin/cmake', '/usr/bin/g++', '/usr', True, False, True), True, 'Qt6Widgets'),
    (
        ToolchainInfo('/usr/bin/cmake', '/usr/bin/g++', '/usr', True, True, False),
        True,
        'gnuradio-qtguiConfig.cmake',
    ),
])
def test_missing_dependencies_skip_explicitly(tmp_path, tc, requires_qt, expected_missing):
    harness = CppVerificationHarness(toolchain=tc)
    result = harness.run_case(CaseSpec(
        name='dep_check',
        workflow='cpp_qt_gui' if requires_qt else 'cpp_nogui',
        project_dir=tmp_path,
        requires_qt=requires_qt,
        requires_gnuradio=True,
    ))

    assert result.status == 'skipped'
    assert result.stages == []
    assert result.skip_reason is not None
    assert expected_missing in result.skip_reason


def test_report_format_and_json_serialization(tmp_path):
    tc = _local_standalone_toolchain()
    ok_proj = _write_cmake_project(tmp_path, 'ok_app', 'int main() { return 0; }\n')
    bad_proj = _write_cmake_project(tmp_path, 'bad_app', 'int main() { bad syntax }\n')
    harness = CppVerificationHarness(toolchain=tc)
    report = harness.run_all([
        CaseSpec(name='ok_app', workflow='raw_project', project_dir=ok_proj, requires_gnuradio=False),
        CaseSpec(name='bad_app', workflow='raw_project', project_dir=bad_proj, requires_gnuradio=False),
    ])

    assert report.has_failures is True
    assert report.summary_counts() == {'passed': 1, 'failed': 1, 'skipped': 0}

    text = report.format_text()
    assert '[PASSED] ok_app' in text
    assert '[FAILED] bad_app' in text
    assert '(failed at build)' in text

    parsed = json.loads(report.to_json())
    assert parsed['summary'] == {'passed': 1, 'failed': 1, 'skipped': 0}
    assert len(parsed['cases']) == 2
    assert parsed['cases'][1]['failed_stage'] == 'build'


def test_cli_unknown_case_and_json_output(tmp_path):
    assert cpp_harness.main(['--case', 'no_such_case']) == 2

    json_out = tmp_path / 'report.json'
    text_out = tmp_path / 'report.txt'
    fake_grc = tmp_path / 'missing_flow.grc'
    rc = cpp_harness.main([
        '--grc', str(fake_grc),
        '--json-out', str(json_out),
        '--text-out', str(text_out),
    ])
    # Either fails at generate (when toolchain present) or skips explicitly (when missing).
    data = json.loads(json_out.read_text(encoding='utf-8'))
    assert text_out.is_file()
    if data['summary']['skipped'] == 1:
        assert rc == 0
    else:
        assert rc == 1
        assert data['cases'][0]['failed_stage'] == 'generate'


def test_hier_block_merges_cmake_cxx_flags(tmp_path):
    proj = _write_cmake_project(tmp_path, 'hb_flags', 'int main() { return 0; }\n')
    fake_hb = tmp_path / 'fake_hb.grc'
    fake_hb.write_text('', encoding='utf-8')
    seen_commands: list[list[str]] = []

    def _fake_runner(cmd, **_kwargs):
        seen_commands.append(list(cmd))
        return subprocess.CompletedProcess(cmd, 0, stdout='', stderr='')

    tc = ToolchainInfo('/usr/bin/cmake', '/usr/bin/g++', '/opt/gr', True, True, True)
    harness = CppVerificationHarness(toolchain=tc, command_runner=_fake_runner)

    def _fake_generate(_grc_path, out_dir, stage_name='generate', **_kwargs):
        return (
            cpp_harness.StageResult(stage=stage_name, ok=True, returncode=0, elapsed_s=0.0),
            out_dir,
            'hb_flags',
        )

    harness._generate_flowgraph = _fake_generate
    result = harness.run_case(CaseSpec(
        name='hb_flags',
        workflow='cpp_hb_nogui',
        project_dir=proj,
        hier_block_specs=(CaseSpec(name='fake_hb', workflow='cpp_hb_nogui', grc_path=fake_hb),),
        cmake_extra_args=('-DCMAKE_CXX_FLAGS=-Wall -Wextra', '-DFOO=1'),
    ))

    assert result.status == 'passed'
    configure_cmd = seen_commands[0]
    cxx_flags = [arg for arg in configure_cmd if arg.startswith('-DCMAKE_CXX_FLAGS=')]
    assert len(cxx_flags) == 1
    assert '-I' in cxx_flags[0]
    assert '-Wall -Wextra' in cxx_flags[0]
    assert '-DFOO=1' in configure_cmd


def test_default_cases_contract():
    cases = {spec.name: spec for spec in default_cases()}
    assert set(cases) == {'cpp_nogui_head_null', 'cpp_qt_gui_smoke', 'cpp_hb_nogui_consumer'}
    assert cases['cpp_nogui_head_null'].execute is True
    assert cases['cpp_nogui_head_null'].grc_path.is_file()
    assert cases['cpp_qt_gui_smoke'].requires_qt is True
    assert cases['cpp_qt_gui_smoke'].execute is False
    assert cases['cpp_qt_gui_smoke'].grc_path.is_file()
    assert cases['cpp_hb_nogui_consumer'].hier_block_specs
    assert cases['cpp_hb_nogui_consumer'].hier_block_specs[0].grc_path.is_file()


@pytest.mark.skipif(
    not os.environ.get('GRC_RUN_CPP_E2E'),
    reason='Opt-in end-to-end GRC C++ build suite; set GRC_RUN_CPP_E2E=1 or run cpp_harness.py',
)
def test_default_grc_cpp_workflows_e2e():
    harness = CppVerificationHarness()
    report = harness.run_all(default_cases())
    assert not report.has_failures, report.format_text()
