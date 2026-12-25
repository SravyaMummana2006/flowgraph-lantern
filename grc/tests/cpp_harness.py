# Copyright 2026 Free Software Foundation, Inc.
#
# This file is part of GNU Radio
#
# SPDX-License-Identifier: GPL-3.0-or-later
#

"""Reusable end-to-end verification harness for GRC C++ code generation.

Orchestrates:
    generate -> configure (CMake) -> build -> optional run

Every stage captures stdout, stderr, exit status, timeout state, and elapsed
wall-clock time. Generated files always go into temporary directories so
checked-in fixtures are never modified.
"""

from __future__ import annotations

import argparse
import dataclasses
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Iterable, Sequence

REPO_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_FIXTURE_DIR = Path(__file__).resolve().parent / 'resources' / 'cpp_harness'
DEFAULT_QT_FIXTURE = Path(__file__).resolve().parent / 'resources' / 'test_cpp_qt_gui_workflow.grc'

# Conservative default timeouts (seconds) suitable for local dev and CI.
DEFAULT_CONFIGURE_TIMEOUT_S = 60.0
DEFAULT_BUILD_TIMEOUT_S = 120.0
DEFAULT_RUN_TIMEOUT_S = 15.0

CommandRunner = Callable[..., subprocess.CompletedProcess]


@dataclass(frozen=True)
class ToolchainInfo:
    """Detected build/runtime dependencies for C++ verification."""

    cmake: str | None
    cxx: str | None
    gnuradio_prefix: str | None
    has_gnuradio_cmake: bool
    has_qt6_widgets: bool
    has_gnuradio_qtgui: bool = True

    def missing_for(self, *, requires_qt: bool = False, requires_gnuradio: bool = True) -> list[str]:
        missing: list[str] = []
        if not self.cmake:
            missing.append('cmake')
        if not self.cxx:
            missing.append('c++ compiler')
        if requires_gnuradio and not self.has_gnuradio_cmake:
            missing.append('GNU Radio CMake package (GnuradioConfig.cmake)')
        if requires_qt:
            if not self.has_qt6_widgets:
                missing.append('Qt6Widgets development package')
            if requires_gnuradio and not self.has_gnuradio_qtgui:
                missing.append('GNU Radio qtgui component (gnuradio-qtguiConfig.cmake)')
        return missing

    def to_dict(self) -> dict:
        return dataclasses.asdict(self)


@dataclass(frozen=True)
class StageResult:
    """Outcome of a single verification stage."""

    stage: str
    ok: bool
    returncode: int | None
    elapsed_s: float
    timed_out: bool = False
    stdout: str = ''
    stderr: str = ''
    command: tuple[str, ...] | None = None
    summary: str = ''

    def to_dict(self) -> dict:
        data = dataclasses.asdict(self)
        data['command'] = list(self.command) if self.command is not None else None
        return data


@dataclass(frozen=True)
class CaseSpec:
    """Declarative specification for one C++ verification case."""

    name: str
    workflow: str
    grc_path: Path | None = None
    project_dir: Path | None = None
    execute: bool = False
    requires_qt: bool = False
    requires_gnuradio: bool = True
    hier_block_specs: tuple[CaseSpec, ...] = ()
    configure_timeout_s: float = DEFAULT_CONFIGURE_TIMEOUT_S
    build_timeout_s: float = DEFAULT_BUILD_TIMEOUT_S
    run_timeout_s: float = DEFAULT_RUN_TIMEOUT_S
    run_args: tuple[str, ...] = ()
    expected_output_substring: str | None = None
    cmake_extra_args: tuple[str, ...] = ()
    extra_block_paths: tuple[Path, ...] = ()
    build_jobs: int = 2


@dataclass
class CaseResult:
    """Aggregated outcome for one verification case."""

    name: str
    workflow: str
    status: str  # 'passed' | 'failed' | 'skipped'
    failed_stage: str | None = None
    skip_reason: str | None = None
    stages: list[StageResult] = field(default_factory=list)
    work_dir: str | None = None

    @property
    def total_elapsed_s(self) -> float:
        return sum(stage.elapsed_s for stage in self.stages)

    def to_dict(self) -> dict:
        return {
            'name': self.name,
            'workflow': self.workflow,
            'status': self.status,
            'failed_stage': self.failed_stage,
            'skip_reason': self.skip_reason,
            'total_elapsed_s': round(self.total_elapsed_s, 4),
            'work_dir': self.work_dir,
            'stages': [stage.to_dict() for stage in self.stages],
        }


@dataclass
class HarnessReport:
    """Structured report covering all executed verification cases."""

    toolchain: ToolchainInfo
    cases: list[CaseResult]

    def summary_counts(self) -> dict[str, int]:
        counts = {'passed': 0, 'failed': 0, 'skipped': 0}
        for case in self.cases:
            counts[case.status] = counts.get(case.status, 0) + 1
        return counts

    @property
    def has_failures(self) -> bool:
        return any(case.status == 'failed' for case in self.cases)

    def to_dict(self) -> dict:
        return {
            'toolchain': self.toolchain.to_dict(),
            'summary': self.summary_counts(),
            'cases': [case.to_dict() for case in self.cases],
        }

    def to_json(self, indent: int = 2) -> str:
        return json.dumps(self.to_dict(), indent=indent)

    def format_text(self) -> str:
        lines = [
            'GRC C++ Verification Harness Report',
            '===================================',
            f"CMake:            {self.toolchain.cmake or 'MISSING'}",
            f"C++ compiler:     {self.toolchain.cxx or 'MISSING'}",
            f"GNU Radio prefix: {self.toolchain.gnuradio_prefix or 'UNKNOWN'}",
            f"Gnuradio CMake:   {'FOUND' if self.toolchain.has_gnuradio_cmake else 'MISSING'}",
            f"gr-qtgui CMake:   {'FOUND' if self.toolchain.has_gnuradio_qtgui else 'MISSING'}",
            f"Qt6Widgets CMake: {'FOUND' if self.toolchain.has_qt6_widgets else 'MISSING'}",
            '',
        ]
        for case in self.cases:
            status = case.status.upper()
            extra = ''
            if case.status == 'failed' and case.failed_stage:
                extra = f' (failed at {case.failed_stage})'
            elif case.status == 'skipped' and case.skip_reason:
                extra = f' ({case.skip_reason})'
            lines.append(
                f'[{status}] {case.name} [{case.workflow}] '
                f'{case.total_elapsed_s:.2f}s{extra}'
            )
            for stage in case.stages:
                tag = 'PASS' if stage.ok else ('TIMEOUT' if stage.timed_out else 'FAIL')
                rc = '-' if stage.returncode is None else str(stage.returncode)
                line = f'  - {stage.stage:<10} {tag:<7} rc={rc:<4} {stage.elapsed_s:.2f}s'
                if stage.summary:
                    line += f'  {stage.summary}'
                lines.append(line)
        counts = self.summary_counts()
        lines.extend([
            '',
            (
                f"Summary: {counts['passed']} passed, "
                f"{counts['failed']} failed, {counts['skipped']} skipped"
            ),
        ])
        return '\n'.join(lines)


def _first_diagnostic(stderr: str, stdout: str, fallback: str) -> str:
    combined = '\n'.join(part for part in (stderr, stdout) if part)
    lines = combined.splitlines()
    patterns = (
        r'CMake Error[^\n]*',
        r'\berror:[^\n]*',
        r'\bfatal error:[^\n]*',
        r'AttributeError:[^\n]*',
        r'TypeError:[^\n]*',
        r'KeyError:[^\n]*',
        r'GRC validation failed[^\n]*',
    )
    for pattern in patterns:
        regex = re.compile(pattern)
        for idx, line in enumerate(lines):
            if regex.search(line):
                msg = line.strip()
                if msg.endswith(':') and idx + 1 < len(lines) and lines[idx + 1].strip():
                    msg = f'{msg} {lines[idx + 1].strip()}'
                return msg[:220]
    for line in lines:
        stripped = line.strip()
        if stripped:
            return stripped[:220]
    return fallback


def _coerce_text(value: str | bytes | None) -> str:
    if value is None:
        return ''
    if isinstance(value, bytes):
        return value.decode('utf-8', errors='replace')
    return value


def _find_cmake_config(names: Sequence[str], search_roots: Sequence[Path]) -> bool:
    for root in search_roots:
        if not root.exists():
            continue
        for libdir in ('lib/cmake', 'lib64/cmake', 'share/cmake', 'lib/x86_64-linux-gnu/cmake'):
            base = root / libdir
            if not base.is_dir():
                continue
            for name in names:
                if (base / name).exists():
                    return True
    return False


def detect_toolchain(prefix: str | None = None) -> ToolchainInfo:
    """Detect available CMake, C++ compiler, GNU Radio, and Qt6Widgets packages."""
    cmake = shutil.which('cmake')
    cxx = shutil.which('c++') or shutil.which('g++') or shutil.which('clang++')

    resolved_prefix = prefix or os.environ.get('GR_PREFIX')
    if not resolved_prefix:
        try:
            from gnuradio import gr
            resolved_prefix = gr.prefix()
        except Exception:
            resolved_prefix = None

    roots: list[Path] = []
    if resolved_prefix:
        roots.append(Path(resolved_prefix))
    for env_path in os.environ.get('CMAKE_PREFIX_PATH', '').split(os.pathsep):
        if env_path:
            roots.append(Path(env_path))
    roots.extend([Path('/usr'), Path('/usr/local')])

    has_gr_cmake = _find_cmake_config(
        ('gnuradio/GnuradioConfig.cmake', 'gnuradio/gnuradio-config.cmake'),
        roots,
    )
    has_gr_qtgui = has_gr_cmake and _find_cmake_config(
        ('gnuradio/gnuradio-qtguiConfig.cmake',),
        roots,
    )
    has_qt6_widgets = _find_cmake_config(
        ('Qt6Widgets/Qt6WidgetsConfig.cmake', 'Qt6Widgets/qt6widgets-config.cmake'),
        roots,
    )
    return ToolchainInfo(
        cmake=cmake,
        cxx=cxx,
        gnuradio_prefix=resolved_prefix,
        has_gnuradio_cmake=has_gr_cmake,
        has_qt6_widgets=has_qt6_widgets,
        has_gnuradio_qtgui=has_gr_qtgui,
    )


def default_block_paths(repo_root: Path = REPO_ROOT) -> list[Path]:
    """Return standard in-tree GRC block paths."""
    paths = [repo_root / 'grc' / 'blocks']
    for entry in sorted(repo_root.iterdir()):
        if entry.is_dir() and entry.name.startswith('gr-'):
            grc_dir = entry / 'grc'
            if grc_dir.is_dir():
                paths.append(grc_dir)
    return paths


def run_command_stage(
    stage: str,
    command: Sequence[str],
    *,
    cwd: Path,
    env: dict[str, str],
    timeout_s: float,
    command_runner: CommandRunner = subprocess.run,
) -> StageResult:
    """Execute one subprocess stage with timing, capture, and timeout handling."""
    cmd_tuple = tuple(str(arg) for arg in command)
    start = time.monotonic()
    try:
        completed = command_runner(
            list(cmd_tuple),
            cwd=str(cwd),
            env=env,
            capture_output=True,
            text=True,
            timeout=timeout_s,
            check=False,
        )
        elapsed = time.monotonic() - start
        stdout = _coerce_text(completed.stdout)
        stderr = _coerce_text(completed.stderr)
        ok = completed.returncode == 0
        summary = '' if ok else _first_diagnostic(stderr, stdout, f'exit code {completed.returncode}')
        return StageResult(
            stage=stage,
            ok=ok,
            returncode=completed.returncode,
            elapsed_s=elapsed,
            timed_out=False,
            stdout=stdout,
            stderr=stderr,
            command=cmd_tuple,
            summary=summary,
        )
    except subprocess.TimeoutExpired as exc:
        elapsed = time.monotonic() - start
        stdout = _coerce_text(exc.stdout)
        stderr = _coerce_text(exc.stderr)
        return StageResult(
            stage=stage,
            ok=False,
            returncode=None,
            elapsed_s=elapsed,
            timed_out=True,
            stdout=stdout,
            stderr=stderr,
            command=cmd_tuple,
            summary=f'Timed out after {timeout_s:.1f}s',
        )


def default_cases() -> list[CaseSpec]:
    """Return the three representative Milestone 1 C++ verification cases."""
    hb_spec = CaseSpec(
        name='harness_hb_nogui_copy',
        workflow='cpp_hb_nogui',
        grc_path=DEFAULT_FIXTURE_DIR / 'harness_hb_nogui_copy.grc',
        execute=False,
    )
    return [
        CaseSpec(
            name='cpp_nogui_head_null',
            workflow='cpp_nogui',
            grc_path=DEFAULT_FIXTURE_DIR / 'harness_nogui_head_null.grc',
            execute=True,
        ),
        CaseSpec(
            name='cpp_qt_gui_smoke',
            workflow='cpp_qt_gui',
            grc_path=DEFAULT_QT_FIXTURE,
            execute=False,
            requires_qt=True,
        ),
        CaseSpec(
            name='cpp_hb_nogui_consumer',
            workflow='cpp_hb_nogui',
            grc_path=DEFAULT_FIXTURE_DIR / 'harness_hb_consumer.grc',
            hier_block_specs=(hb_spec,),
            execute=False,
        ),
    ]


class CppVerificationHarness:
    """Reusable orchestrator for generating, building, and running GRC C++ flows."""

    def __init__(
        self,
        *,
        toolchain: ToolchainInfo | None = None,
        repo_root: Path = REPO_ROOT,
        command_runner: CommandRunner = subprocess.run,
        keep_temp: bool = False,
    ):
        self.toolchain = toolchain or detect_toolchain()
        self.repo_root = Path(repo_root)
        self.command_runner = command_runner
        self.keep_temp = keep_temp
        self._platforms: dict[tuple[str, ...], object] = {}

    def _base_env(self, hier_dir: Path | None = None) -> dict[str, str]:
        env = os.environ.copy()
        env['LC_ALL'] = 'C'
        if self.toolchain.gnuradio_prefix:
            prefix = self.toolchain.gnuradio_prefix
            lib_dir = os.path.join(prefix, 'lib')
            existing_ld = env.get('LD_LIBRARY_PATH', '')
            env['LD_LIBRARY_PATH'] = (
                f'{lib_dir}{os.pathsep}{existing_ld}' if existing_ld else lib_dir
            )
        if hier_dir is not None:
            env['GRC_HIER_PATH'] = str(hier_dir)
        return env

    def _get_platform(self, extra_block_paths: Sequence[Path]):
        all_paths = [str(p) for p in default_block_paths(self.repo_root)]
        for extra in extra_block_paths:
            extra_str = str(extra)
            if extra_str not in all_paths:
                all_paths.append(extra_str)
        cache_key = tuple(all_paths)
        if cache_key not in self._platforms:
            from gnuradio import gr
            from grc.core.platform import Platform

            platform = Platform(
                name='GRC C++ Verification Harness',
                prefs=None,
                version=gr.version(),
                install_prefix=self.toolchain.gnuradio_prefix or gr.prefix(),
            )
            platform.build_library(all_paths)
            self._platforms[cache_key] = platform
        return self._platforms[cache_key]

    def _generate_flowgraph(
        self,
        grc_path: Path,
        out_dir: Path,
        *,
        stage_name: str = 'generate',
        extra_block_paths: Sequence[Path] = (),
    ) -> tuple[StageResult, Path | None, str | None]:
        out_dir.mkdir(parents=True, exist_ok=True)
        start = time.monotonic()
        try:
            platform = self._get_platform(extra_block_paths)
            fg = platform.make_flow_graph(str(grc_path))
            fg.rewrite()
            fg.validate()
            if not fg.is_valid():
                errors = '\n'.join(fg.get_error_messages())
                return (
                    StageResult(
                        stage=stage_name,
                        ok=False,
                        returncode=1,
                        elapsed_s=time.monotonic() - start,
                        stderr=errors,
                        summary=_first_diagnostic(errors, '', 'GRC validation failed'),
                    ),
                    None,
                    None,
                )
            fg_id = fg.get_option('id')
            generator = platform.Generator(fg, str(out_dir))
            generator.write()
            project_dir = out_dir / fg_id
            return (
                StageResult(
                    stage=stage_name,
                    ok=True,
                    returncode=0,
                    elapsed_s=time.monotonic() - start,
                    stdout=f'Generated {fg_id} into {project_dir}',
                ),
                project_dir,
                fg_id,
            )
        except Exception as exc:  # noqa: BLE001 - capture exact generator exception
            msg = f'{type(exc).__name__}: {exc}'
            return (
                StageResult(
                    stage=stage_name,
                    ok=False,
                    returncode=1,
                    elapsed_s=time.monotonic() - start,
                    stderr=msg,
                    summary=msg[:200],
                ),
                None,
                None,
            )

    def run_case(self, spec: CaseSpec) -> CaseResult:
        """Run a single CaseSpec from dependency check through optional execution."""
        missing = self.toolchain.missing_for(
            requires_qt=spec.requires_qt,
            requires_gnuradio=spec.requires_gnuradio,
        )
        if missing:
            return CaseResult(
                name=spec.name,
                workflow=spec.workflow,
                status='skipped',
                skip_reason='missing dependencies: ' + ', '.join(missing),
            )

        tmp_ctx = None
        if self.keep_temp:
            work_root = Path(tempfile.mkdtemp(prefix=f'grc_cpp_harness_{spec.name}_'))
        else:
            tmp_ctx = tempfile.TemporaryDirectory(prefix=f'grc_cpp_harness_{spec.name}_')
            work_root = Path(tmp_ctx.name)

        stages: list[StageResult] = []
        try:
            hier_dir: Path | None = None
            extra_blocks = list(spec.extra_block_paths)
            extra_include_flags: list[str] = []
            cmake_args = list(spec.cmake_extra_args)

            if spec.hier_block_specs:
                hier_dir = work_root / 'hier'
                hier_dir.mkdir(parents=True, exist_ok=True)
                for hb_spec in spec.hier_block_specs:
                    if hb_spec.grc_path is None:
                        raise ValueError(f'Hier block spec {hb_spec.name!r} requires grc_path')
                    hb_stage, _, _ = self._generate_flowgraph(
                        hb_spec.grc_path,
                        hier_dir,
                        stage_name=f'generate_hier:{hb_spec.name}',
                    )
                    stages.append(hb_stage)
                    if not hb_stage.ok:
                        return CaseResult(
                            name=spec.name,
                            workflow=spec.workflow,
                            status='failed',
                            failed_stage=hb_stage.stage,
                            stages=stages,
                            work_dir=str(work_root) if self.keep_temp else None,
                        )
                extra_blocks.append(hier_dir)
                cxx_flag_parts = [f'-I{hier_dir}']
                remaining_args: list[str] = []
                for arg in cmake_args:
                    if arg.startswith('-DCMAKE_CXX_FLAGS='):
                        existing = arg.split('=', 1)[1].strip()
                        if existing:
                            cxx_flag_parts.append(existing)
                    else:
                        remaining_args.append(arg)
                extra_include_flags.append(f"-DCMAKE_CXX_FLAGS={' '.join(cxx_flag_parts)}")
                cmake_args = remaining_args

            if spec.project_dir is not None:
                project_dir = work_root / spec.name
                shutil.copytree(spec.project_dir, project_dir)
                target_id = spec.name
            elif spec.grc_path is not None:
                gen_out = work_root / 'generated'
                gen_stage, project_dir, target_id = self._generate_flowgraph(
                    spec.grc_path,
                    gen_out,
                    extra_block_paths=extra_blocks,
                )
                stages.append(gen_stage)
                if not gen_stage.ok or project_dir is None or target_id is None:
                    return CaseResult(
                        name=spec.name,
                        workflow=spec.workflow,
                        status='failed',
                        failed_stage='generate',
                        stages=stages,
                        work_dir=str(work_root) if self.keep_temp else None,
                    )
            else:
                raise ValueError(f'CaseSpec {spec.name!r} requires either grc_path or project_dir')

            build_dir = project_dir / 'build'
            build_dir.mkdir(parents=True, exist_ok=True)
            env = self._base_env(hier_dir=hier_dir)

            configure_cmd: list[str] = [
                self.toolchain.cmake or 'cmake',
                '-S', str(project_dir),
                '-B', str(build_dir),
            ]
            if self.toolchain.gnuradio_prefix:
                configure_cmd.append(f'-DCMAKE_PREFIX_PATH={self.toolchain.gnuradio_prefix}')
            configure_cmd.extend(extra_include_flags)
            configure_cmd.extend(cmake_args)

            cfg_stage = run_command_stage(
                'configure',
                configure_cmd,
                cwd=build_dir,
                env=env,
                timeout_s=spec.configure_timeout_s,
                command_runner=self.command_runner,
            )
            stages.append(cfg_stage)
            if not cfg_stage.ok:
                return CaseResult(
                    name=spec.name,
                    workflow=spec.workflow,
                    status='failed',
                    failed_stage='configure',
                    stages=stages,
                    work_dir=str(work_root) if self.keep_temp else None,
                )

            build_cmd = [
                self.toolchain.cmake or 'cmake',
                '--build', str(build_dir),
                '--parallel', str(spec.build_jobs),
            ]
            build_stage = run_command_stage(
                'build',
                build_cmd,
                cwd=build_dir,
                env=env,
                timeout_s=spec.build_timeout_s,
                command_runner=self.command_runner,
            )
            stages.append(build_stage)
            if not build_stage.ok:
                return CaseResult(
                    name=spec.name,
                    workflow=spec.workflow,
                    status='failed',
                    failed_stage='build',
                    stages=stages,
                    work_dir=str(work_root) if self.keep_temp else None,
                )

            if spec.execute:
                exe_path = build_dir / target_id
                if os.name == 'nt' and not exe_path.exists():
                    exe_path = build_dir / f'{target_id}.exe'
                run_stage = run_command_stage(
                    'run',
                    [str(exe_path), *spec.run_args],
                    cwd=project_dir,
                    env=env,
                    timeout_s=spec.run_timeout_s,
                    command_runner=self.command_runner,
                )
                if (
                    run_stage.ok
                    and spec.expected_output_substring is not None
                    and spec.expected_output_substring not in run_stage.stdout
                ):
                    run_stage = dataclasses.replace(
                        run_stage,
                        ok=False,
                        summary=(
                            f'Expected stdout to contain '
                            f'{spec.expected_output_substring!r}'
                        ),
                    )
                stages.append(run_stage)
                if not run_stage.ok:
                    return CaseResult(
                        name=spec.name,
                        workflow=spec.workflow,
                        status='failed',
                        failed_stage='run',
                        stages=stages,
                        work_dir=str(work_root) if self.keep_temp else None,
                    )

            return CaseResult(
                name=spec.name,
                workflow=spec.workflow,
                status='passed',
                stages=stages,
                work_dir=str(work_root) if self.keep_temp else None,
            )
        finally:
            if tmp_ctx is not None:
                tmp_ctx.cleanup()

    def run_all(self, specs: Iterable[CaseSpec]) -> HarnessReport:
        """Execute all provided CaseSpecs and return a HarnessReport."""
        results = [self.run_case(spec) for spec in specs]
        return HarnessReport(toolchain=self.toolchain, cases=results)


def _parse_args(argv: Sequence[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description='End-to-end verification harness for GRC C++ code generation.',
    )
    parser.add_argument(
        '--case',
        action='append',
        dest='cases',
        help='Case name from default_cases() to run (repeatable). Defaults to all.',
    )
    parser.add_argument(
        '--grc',
        type=Path,
        action='append',
        dest='grc_files',
        help='Ad-hoc .grc flowgraph to verify (repeatable).',
    )
    parser.add_argument(
        '--execute',
        action='store_true',
        help='Execute ad-hoc --grc cases after building.',
    )
    parser.add_argument(
        '--prefix',
        help='GNU Radio install prefix (defaults to GR_PREFIX or gr.prefix()).',
    )
    parser.add_argument('--configure-timeout', type=float, default=DEFAULT_CONFIGURE_TIMEOUT_S)
    parser.add_argument('--build-timeout', type=float, default=DEFAULT_BUILD_TIMEOUT_S)
    parser.add_argument('--run-timeout', type=float, default=DEFAULT_RUN_TIMEOUT_S)
    parser.add_argument('--json-out', type=Path, help='Write JSON report to this path.')
    parser.add_argument('--text-out', type=Path, help='Write text report to this path.')
    parser.add_argument('--keep-temp', action='store_true', help='Retain temp build directories.')
    return parser.parse_args(argv)


def main(argv: Sequence[str] | None = None) -> int:
    args = _parse_args(argv)
    specs: list[CaseSpec] = []

    if args.grc_files:
        for grc_file in args.grc_files:
            specs.append(CaseSpec(
                name=grc_file.stem,
                workflow='custom',
                grc_path=grc_file.resolve(),
                execute=args.execute,
                configure_timeout_s=args.configure_timeout,
                build_timeout_s=args.build_timeout,
                run_timeout_s=args.run_timeout,
            ))
    else:
        available = default_cases()
        if args.cases:
            by_name = {spec.name: spec for spec in available}
            unknown = [name for name in args.cases if name not in by_name]
            if unknown:
                sys.stderr.write(f"Unknown case(s): {', '.join(unknown)}\n")
                return 2
            selected = [by_name[name] for name in args.cases]
        else:
            selected = available
        for spec in selected:
            specs.append(dataclasses.replace(
                spec,
                configure_timeout_s=args.configure_timeout,
                build_timeout_s=args.build_timeout,
                run_timeout_s=args.run_timeout,
            ))

    harness = CppVerificationHarness(
        toolchain=detect_toolchain(prefix=args.prefix),
        keep_temp=args.keep_temp,
    )
    report = harness.run_all(specs)
    text_report = report.format_text()
    print(text_report)

    if args.text_out:
        args.text_out.parent.mkdir(parents=True, exist_ok=True)
        args.text_out.write_text(text_report + '\n', encoding='utf-8')
    if args.json_out:
        args.json_out.parent.mkdir(parents=True, exist_ok=True)
        args.json_out.write_text(report.to_json() + '\n', encoding='utf-8')

    return 1 if report.has_failures else 0


if __name__ == '__main__':
    sys.exit(main())
