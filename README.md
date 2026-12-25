# GRC C++ Code-Generation Reliability

Standalone overlay and patch containing C++ code-generation reliability fixes and an end-to-end verification harness for GNU Radio Companion (GRC), developed against GNU Radio base commit:

```text
ebfc0b06f4d3026565581c2e347ea56a1d6eea82
```

This repository is meant to be applied on top of a GNU Radio checkout. It does not bundle GNU Radio itself or its commit history.

## What Is Included

- `patches/cpp-codegen-reliability.patch` — full diff relative to GNU Radio commit `ebfc0b06f4d3026565581c2e347ea56a1d6eea82`.
- `grc/core/Config.py` — adds `Config.cmake_version` to emit only valid `MAJOR.MINOR` version strings (omitting git-hash dev versions, empty strings, and `0.0.0`).
- `grc/workflows/common.py` — derives CMake `COMPONENTS` from linked GNU Radio targets, deduplicates default targets (filtering falsy entries before sorting), fixes C++ `_parameter_types()` handling, quotes `GR_MESSAGE_DOMAIN` port keys directly in C++ `_connections()`, and fixes C++ bus-port connection mapping (#7069).
- `grc/workflows/cpp_nogui/CMakeLists.txt.mako` — uses `config.cmake_version`, `components`, and sets `CMAKE_CXX_STANDARD 17` (required for `std::string_view` in blocks like `blocks_throttle2`).
- `grc/workflows/cpp_qt_gui/CMakeLists.txt.mako` — uses `config.cmake_version` and `components`.
- `grc/workflows/cpp_hb_nogui/CMakeLists.txt.mako` — uses `config.cmake_version` and `components`.
- `grc/workflows/cpp_hb_nogui/cpp_hier_block.py` — aligns generated `.block.yml` declarations/factory calls with `{cls}::sptr` and positional `{cls}::make(...)`, and uses pad `label` for message-port IDs.
- `grc/workflows/cpp_hb_nogui/flow_graph_hb_nogui.hpp.mako` — adds defaulted `make()` declaration and constructor member initializers, switches multi-port vector signatures to `gr::io_signature::make(n, n, {...})`, emits `pmt::mp("...")` with semicolons, and marks out-of-class definitions `inline` for multi-TU linking.
- `grc/tests/cpp_harness.py` — reusable verification harness running `dependency check -> generate -> configure -> build -> optional run` in temporary directories.
- `grc/tests/CPP_HARNESS.md` — usage, CLI flags, defect notes, and verification details for the harness.
- `grc/tests/test_cpp_*.py` — regression tests for CMake version handling, component discovery, C++17 and Qt target deduplication, hier-block interfaces/parameters/signatures/message ports/multi-TU linking, bus-port mapping, and harness contracts.
- `grc/tests/resources/cpp_harness/*.grc` — 10 minimal flowgraph fixtures used by the tests and harness.

## Applying to a GNU Radio Checkout

Apply the patch onto a clean checkout at `ebfc0b06f4d3026565581c2e347ea56a1d6eea82`:

```bash
git checkout ebfc0b06f4d3026565581c2e347ea56a1d6eea82
git apply /path/to/flowgraph-lantern/patches/cpp-codegen-reliability.patch
```

(Alternatively, copy the `grc/` directory into your checkout.)

## Running Tests and the Harness

See [`grc/tests/CPP_HARNESS.md`](grc/tests/CPP_HARNESS.md) for full CLI options. Common commands:

```bash
# Focused C++ generator and harness tests
python3 -m pytest \
    grc/tests/test_cpp_cmake_version.py \
    grc/tests/test_cpp_cmake_components.py \
    grc/tests/test_cpp_hb_interface.py \
    grc/tests/test_cpp_bus_ports.py \
    grc/tests/test_cpp_harness.py -v

# Live C++ harness against an installed GNU Radio prefix
python3 -m grc.tests.cpp_harness --prefix /path/to/gnuradio-prefix
```

## Verification Summary

Verified on Ubuntu 24.04 (WSL2, Python 3.12.3, `/usr/bin/c++`, local GNU Radio install built without `gr-qtgui`):

- Focused C++ & generator pytest run on the isolated branch (`test_cpp_cmake_version.py`, `test_cpp_cmake_components.py`, `test_cpp_hb_interface.py`, `test_cpp_bus_ports.py`, `test_cpp_harness.py`, `test_cpp.py`, `test_generator.py`): **`66 passed, 1 skipped`** (skip is opt-in `GRC_RUN_CPP_E2E=1`). This includes compiling, linking, and running a 2-TU consumer against a generated parameterized hier block.
- Live C++ verification harness across default and extra fixtures: **`7 passed, 0 failed, 1 skipped`**
  - Passed: `cpp_nogui_head_null`, `cpp_hb_nogui_consumer`, `cpp_nogui_throttle2`, `cpp_hb_param_consumer`, `cpp_hb_multiport_consumer`, `cpp_hb_msg_consumer`, `cpp_bus_ports_consumer`.
  - Skipped: `cpp_qt_gui_smoke` (`gnuradio-qtguiConfig.cmake` missing in the local GNU Radio install).

## Known Limitations

- **`cpp_qt_gui` live configure/build is unverified locally** because `gr-qtgui` is not installed in the local GNU Radio prefix. Only template rendering and target deduplication are tested.
- **Legacy `cpp_hb_qt_gui`** is intentionally untouched.
- **Pre-existing C++ codegen issues left out of scope:** `thread_safe_setters` emits commented Python lock code and `return;`, `Block.get_cpp_value()` does not escape inner double quotes in string values, `_variable_types()` / `format_expr()` and `_blocks()` regex translations are unchanged, `flow_graph_hb_nogui.hpp.mako` appends `_` when `id == 'top_block'`, generated `.block.yml` files emit `templates['import']` rather than `templates['imports']`, and `gr-video-sdl`'s `video_sdl` vs `video-sdl` mismatch is unchanged.
