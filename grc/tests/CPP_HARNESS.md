# GRC C++ End-to-End Verification Harness

Existing GRC tests mostly check that C++ files are written to disk, not whether the generated project actually configures with CMake, compiles, links, or runs. `grc/tests/cpp_harness.py` was added to fill that gap using temporary build directories so checked-in fixtures are never modified.

## Pipeline

For each `CaseSpec`, the harness runs:

```text
dependency check -> generate (GRC) -> configure (CMake) -> build -> optional run
```

Each stage records `stdout`, `stderr`, exit status, timeout state, command line, and wall-clock elapsed time. Missing toolchain or GNU Radio dependencies are reported as `SKIPPED` rather than failing or silently passing.

When a case defines `hier_block_specs`, the harness generates each hierarchical block into a temporary `hier/` directory, passes it via `extra_block_paths` and `GRC_HIER_PATH`, and adds `-I<hier_dir>` to `CMAKE_CXX_FLAGS` (merging with any existing `-DCMAKE_CXX_FLAGS=...` in `cmake_extra_args`).

## Default Cases

`default_cases()` defines three cases:

- `cpp_nogui_head_null` (`cpp_nogui`): generates, configures, builds, and runs `grc/tests/resources/cpp_harness/harness_nogui_head_null.grc` (`null_source -> head(1024) -> null_sink`).
- `cpp_qt_gui_smoke` (`cpp_qt_gui`): generates, configures, and builds `grc/tests/resources/test_cpp_qt_gui_workflow.grc` without launching the GUI. Skipped if `Qt6WidgetsConfig.cmake` or `gnuradio-qtguiConfig.cmake` is missing.
- `cpp_hb_nogui_consumer` (`cpp_hb_nogui`): generates `grc/tests/resources/cpp_harness/harness_hb_nogui_copy.grc`, then generates, configures, and builds `grc/tests/resources/cpp_harness/harness_hb_consumer.grc`.

Additional fixtures under `grc/tests/resources/cpp_harness/` cover `blocks_throttle2` (reusing `test_cpp_nogui_workflow.grc`), parameterized hier blocks, multi-port vector signatures, message ports, and bus-port connections.

## Defects Found and Fixed

Running the harness against real GNU Radio builds exposed several concrete bugs in the active C++ workflows:

1. **Invalid CMake version string (`grc/core/Config.py`, active `CMakeLists.txt.mako`):** Git-hash development versions (like `ce7ce9da0`) were passed straight to `find_package(Gnuradio "...")`. Added `Config.cmake_version` so only valid `MAJOR.MINOR` versions are emitted; dev hashes, empty strings, and `0.0.0` omit the version argument.
2. **CMake `COMPONENTS` mismatch (`grc/workflows/common.py`, active `CMakeLists.txt.mako`):** `COMPONENTS` was built from `enabled_components` instead of the targets referenced by `target_link_libraries`. Added `gnuradio_components_from_links()` so requested components match the linked GNU Radio targets (and omit `COMPONENTS` when empty).
3. **C++ standard and duplicate Qt target (`cpp_nogui/CMakeLists.txt.mako`, `grc/workflows/common.py`):** Bumped `cpp_nogui` from C++14 to C++17 (required by `std::string_view` in `blocks_throttle2`), and filtered default components (`blocks`, and `qtgui` for `qt_gui`) out of `extra_links` so `gnuradio::gnuradio-qtgui` is linked once.
4. **Hier-block class interface (`cpp_hb_nogui/cpp_hier_block.py`):** Generated `.block.yml` referenced `{cls}_sptr` and `make_{cls}()`, while the header defined `{cls}::sptr` and `{cls}::make()`. Updated `.block.yml` generation to match the header.
5. **Parameterized hier blocks (`grc/workflows/common.py`, `cpp_hb_nogui/`):** Fixed `_parameter_types()` to handle `eng_float`, `intx`, `long`, `str`, and `complex` without mutating `orig_cpp_templates` or quoting numeric defaults; emitted positional `::make(...)` in `.block.yml`, default arguments on the declaration, and constructor member initializers in the header.
6. **Multi-port vector `io_signature` (`cpp_hb_nogui/flow_graph_hb_nogui.hpp.mako`):** Replaced invalid Python-list syntax in `gr::io_signaturev(..., [...])` with `gr::io_signature::make(n, n, {...})`.
7. **Message ports in `cpp_hb_nogui` (`cpp_hier_block.py`, `flow_graph_hb_nogui.hpp.mako`, `common.py`):** Used the pad `label` parameter instead of `port.id`, registered message ports with `pmt::mp("...")` and semicolons, and quoted `GR_MESSAGE_DOMAIN` keys directly in `CppGeneratorBase._connections()` so labels containing digits are not stripped.
8. **Multi-TU ODR errors (`flow_graph_hb_nogui.hpp.mako`):** Marked out-of-class definitions (`ctor`, `dtor`, `get_*`, `set_*`, `make`) `inline` so a generated header can be included from more than one `.cpp` file.
9. **Bus-port connections (#7069, `grc/workflows/common.py`):** Iterated `zip(porta.bus_structure, portb.bus_structure)` instead of using `porta.bus_structure` for both ends.
10. **Harness fixes from final review (`grc/tests/cpp_harness.py`, `grc/workflows/common.py`):**
    - Detected `gnuradio/gnuradio-qtguiConfig.cmake` alongside `Qt6WidgetsConfig.cmake` so headless GNU Radio builds without `gr-qtgui` skip cleanly instead of failing at configure.
    - Merged `-DCMAKE_CXX_FLAGS=...` entries from `cmake_extra_args` with `-I<hier_dir>` instead of overwriting the include flag.
    - Filtered falsy entries before `sorted()` in `extra_links`.

## Running Locally

```bash
python3 -m grc.tests.cpp_harness --prefix /path/to/gnuradio-prefix
```

Useful flags:

- `--case <name>` (repeatable): run selected cases from `default_cases()`.
- `--grc <path>` (repeatable): run ad-hoc `.grc` flowgraphs.
- `--execute`: execute ad-hoc `--grc` targets after building.
- `--prefix <path>`: GNU Radio install prefix (defaults to `GR_PREFIX` or `gr.prefix()`).
- `--configure-timeout`, `--build-timeout`, `--run-timeout`: per-stage timeouts in seconds.
- `--json-out`, `--text-out`: write structured JSON or plain-text reports.
- `--keep-temp`: keep temporary build directories for inspection.

Exit codes: `0` when all cases pass or are skipped for missing dependencies, `1` when any case fails, `2` on invalid `--case` arguments.

## Automated Tests

```bash
# Harness unit/contract tests (no GNU Radio build required for standalone cases)
python3 -m pytest grc/tests/test_cpp_harness.py -v

# Focused C++ generator tests
python3 -m pytest \
    grc/tests/test_cpp_cmake_version.py \
    grc/tests/test_cpp_cmake_components.py \
    grc/tests/test_cpp_hb_interface.py \
    grc/tests/test_cpp_bus_ports.py \
    grc/tests/test_cpp_harness.py -v

# Opt-in live run of default_cases() through pytest
GRC_RUN_CPP_E2E=1 python3 -m pytest grc/tests/test_cpp_harness.py -v
```

## Latest Verification Results

Verified in WSL2 Ubuntu 24.04 (Python 3.12.3, `g++` via `/usr/bin/c++`, GNU Radio installed without `gr-qtgui` at the local install prefix):

- Non-example GRC test suite (`grc/tests`, excluding `test_qtbot.py` and `resources`, `-m "not examples"`, `QT_QPA_PLATFORM=offscreen`): **`155 passed, 1 skipped`** (the skip is the opt-in `GRC_RUN_CPP_E2E` test). This includes `test_cpp_hb_nogui_multi_tu_consumer_links_and_runs`, which compiles, links, and runs a 2-TU consumer against the generated parameterized hier block.
- Live C++ harness run (default cases plus extra fixtures): **`7 passed, 0 failed, 1 skipped`**:
  - `cpp_nogui_head_null`: passed (generate, configure, build, run)
  - `cpp_qt_gui_smoke`: **skipped** (`missing dependencies: GNU Radio qtgui component (gnuradio-qtguiConfig.cmake)`)
  - `cpp_hb_nogui_consumer`: passed (generate hier, generate, configure, build)
  - `cpp_nogui_throttle2`: passed (generate, configure, build)
  - `cpp_hb_param_consumer`: passed (generate hier, generate, configure, build, run)
  - `cpp_hb_multiport_consumer`: passed (generate hier, generate, configure, build, run)
  - `cpp_hb_msg_consumer`: passed (generate hier, generate, configure, build, run)
  - `cpp_bus_ports_consumer`: passed (generate, configure, build, run)

## Known Limitations and Unverified Areas

- **`cpp_qt_gui` live build is unverified here:** `Qt6WidgetsConfig.cmake` is installed, but the local GNU Radio install does not contain `gnuradio-qtguiConfig.cmake`. Only CMake template rendering and link deduplication were tested for `cpp_qt_gui`.
- **Legacy `cpp_hb_qt_gui`:** Intentionally untouched.
- **Pre-existing C++ codegen gaps (out of scope):**
  - `thread_safe_setters` still emits commented Python lock lines and `return;` in C++ templates.
  - `Block.get_cpp_value()` does not escape inner double quotes in string values (e.g. `say "hi"` emits `"say "hi""`).
  - `_variable_types()` / `format_expr()` issues (such as comprehensions, `math.pi`, and `dict.entries()`) and `_blocks()` regex translations were not changed.
  - `flow_graph_hb_nogui.hpp.mako` appends `_` when a hier block has `id == 'top_block'`, which `cpp_hier_block.py` does not mirror.
  - Generated `.block.yml` files emit `templates['import']` rather than `templates['imports']`, producing a pre-existing warning on load (`Ignoring extra key 'import'`).
  - `gr-video-sdl` link/component naming mismatch (`video_sdl` vs `video-sdl`) was not changed.
