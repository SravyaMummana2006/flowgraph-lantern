# GRC C++ Code-Generation Reliability

Fixes and an end-to-end verification harness for GNU Radio Companion's (GRC) generated C++ projects, built as an overlay against GNU Radio commit `ebfc0b06f4d3026565581c2e347ea56a1d6eea82`.

GRC's existing tests mainly verify that generated files are written to disk. This project tests and repairs the full path from flowgraph to working binary:

```text
GRC flowgraph -> C++ generation -> CMake configuration -> compilation -> linking -> optional execution
```

## Verification Pipeline

```mermaid
flowchart LR
    FG["GRC flowgraph (.grc)"] --> DEP{"Toolchain &<br/>GNU Radio deps?"}
    DEP -- "missing" --> SKIP["SKIPPED<br/>(report missing dep)"]
    DEP -- "present" --> GEN["Generate C++<br/>(GRC)"]
    GEN --> CFG["Configure<br/>(CMake)"]
    CFG --> BUILD["Compile & Link<br/>(C++ compiler)"]
    BUILD --> EXEC{"execute=True?"}
    EXEC -- "yes" --> RUN["Run binary<br/>(with timeout)"]
    EXEC -- "no" --> PASS["PASSED"]
    RUN --> PASS
    GEN -- "error" --> FAIL["FAILED<br/>(stage diagnostic)"]
    CFG -- "error" --> FAIL
    BUILD -- "error / timeout" --> FAIL
    RUN -- "error / timeout" --> FAIL

    classDef pass fill:#e6f4ea,stroke:#1e8e3e,color:#137333,stroke-width:1.5px;
    classDef skip fill:#fef7e0,stroke:#f9ab00,color:#b06000,stroke-width:1.5px,stroke-dasharray: 5 4;
    classDef fail fill:#fce8e6,stroke:#d93025,color:#a50e0e,stroke-width:1.5px;
    classDef neutral fill:#f1f3f4,stroke:#5f6368,color:#202124,stroke-width:1px;

    class GEN,CFG,BUILD,RUN,PASS pass;
    class SKIP skip;
    class FAIL fail;
    class FG,DEP,EXEC neutral;
```

All generated projects and build directories live in temporary directories, so checked-in `.grc` fixtures are never modified. Each stage captures `stdout`, `stderr`, exit status, timeout state, command line, and wall-clock elapsed time.

## What Changed

| Area | Files | Change |
| --- | --- | --- |
| CMake version argument | `grc/core/Config.py`, active `CMakeLists.txt.mako` | Added `Config.cmake_version` to emit valid `MAJOR.MINOR` versions only; omits git-hash dev versions, empty strings, and `0.0.0`. |
| GNU Radio `COMPONENTS` | `grc/workflows/common.py`, active `CMakeLists.txt.mako` | Added `gnuradio_components_from_links()` so `find_package(Gnuradio ... COMPONENTS ...)` matches linked targets and omits `COMPONENTS` when empty. |
| C++17 & Qt link dedup | `grc/workflows/cpp_nogui/CMakeLists.txt.mako`, `grc/workflows/common.py` | Bumped `cpp_nogui` to C++17 (needed for `std::string_view` in `blocks_throttle2`), filtered default targets (`blocks`, and `qtgui` for `qt_gui`) out of `extra_links`, and skipped falsy link entries before sorting. |
| Hier-block interface | `grc/workflows/cpp_hb_nogui/cpp_hier_block.py` | Aligned generated `.block.yml` declarations and factory calls with `{cls}::sptr` and `{cls}::make(...)` instead of `{cls}_sptr` and `make_{cls}()`. |
| Parameterized hier blocks | `grc/workflows/common.py`, `cpp_hier_block.py`, `flow_graph_hb_nogui.hpp.mako` | Updated `_parameter_types()` for `eng_float`, `intx`, `long`, `str`, and `complex` without mutating `orig_cpp_templates` or quoting numeric defaults; emitted positional `::make(...)`, defaulted declaration parameters, and constructor member initializers. |
| Multi-port / vector signatures | `grc/workflows/cpp_hb_nogui/flow_graph_hb_nogui.hpp.mako` | Replaced invalid `gr::io_signaturev(..., [...])` syntax with `gr::io_signature::make(n, n, {...})`. |
| Message ports | `cpp_hier_block.py`, `flow_graph_hb_nogui.hpp.mako`, `common.py` | Used the pad `label` for message-port IDs, registered ports with `pmt::mp("...")` and semicolons, and quoted `GR_MESSAGE_DOMAIN` keys directly in C++ `_connections()`. |
| Multi-TU ODR safety | `grc/workflows/cpp_hb_nogui/flow_graph_hb_nogui.hpp.mako` | Marked all out-of-class definitions (`ctor`, `dtor`, `get_*`, `set_*`, `make`) `inline` so a generated header can be included from multiple `.cpp` files without multiple-definition linker errors. |
| Bus-port mapping (`#7069`) | `grc/workflows/common.py` | Iterated `zip(porta.bus_structure, portb.bus_structure)` instead of indexing both source and sink with `porta.bus_structure`. |
| Verification harness | `grc/tests/cpp_harness.py`, `grc/tests/CPP_HARNESS.md` | Added reusable `CaseSpec` / `CppVerificationHarness` CLI and Python API, checking both `Qt6WidgetsConfig.cmake` and `gnuradio-qtguiConfig.cmake` and merging `-DCMAKE_CXX_FLAGS=...` with `-I<hier_dir>`. |

Detailed harness flags, report format, and design notes are in [`grc/tests/CPP_HARNESS.md`](grc/tests/CPP_HARNESS.md).

## Repository Layout

```text
.
├── README.md
├── patches/
│   └── cpp-codegen-reliability.patch
└── grc/
    ├── core/
    │   └── Config.py
    ├── workflows/
    │   ├── common.py
    │   ├── cpp_nogui/CMakeLists.txt.mako
    │   ├── cpp_qt_gui/CMakeLists.txt.mako
    │   └── cpp_hb_nogui/
    │       ├── CMakeLists.txt.mako
    │       ├── cpp_hier_block.py
    │       └── flow_graph_hb_nogui.hpp.mako
    └── tests/
        ├── CPP_HARNESS.md
        ├── cpp_harness.py
        ├── test_cpp_bus_ports.py
        ├── test_cpp_cmake_components.py
        ├── test_cpp_cmake_version.py
        ├── test_cpp_harness.py
        ├── test_cpp_hb_interface.py
        └── resources/cpp_harness/
            ├── harness_cpp_bus_ports.grc
            ├── harness_hb_consumer.grc
            ├── harness_hb_msg_consumer.grc
            ├── harness_hb_multiport_consumer.grc
            ├── harness_hb_nogui_copy.grc
            ├── harness_hb_nogui_msg.grc
            ├── harness_hb_nogui_multiport.grc
            ├── harness_hb_nogui_param.grc
            ├── harness_hb_param_consumer.grc
            └── harness_nogui_head_null.grc
```

`patches/cpp-codegen-reliability.patch` is a unified diff against GNU Radio commit `ebfc0b06f4d3026565581c2e347ea56a1d6eea82` covering 24 files (`3609 insertions(+), 55 deletions(-)`): the 7 modified files under `grc/core/` and `grc/workflows/`, plus the harness, `CPP_HARNESS.md`, 5 test files, and 10 `.grc` fixtures.

## Setup and Running

**Prerequisite:** Running the live C++ harness requires an already built and installed GNU Radio prefix (with `GnuradioConfig.cmake`), plus `cmake` and a C++17 compiler. Building or running `cpp_qt_gui` flows additionally requires Qt6 development packages (`Qt6WidgetsConfig.cmake`) and GNU Radio built with `gr-qtgui` (`gnuradio-qtguiConfig.cmake`).

### 1. Open Ubuntu 24.04 (Windows PowerShell)

```powershell
wsl -d Ubuntu-24.04
```

### 2. Clone both repositories and check out the tested base commit (Ubuntu WSL)

```bash
git clone https://github.com/SravyaMummana2006/flowgraph-lantern.git ~/flowgraph-lantern
git clone https://github.com/gnuradio/gnuradio.git ~/gnuradio
cd ~/gnuradio
git checkout ebfc0b06f4d3026565581c2e347ea56a1d6eea82
```

### 3. Apply the source overlay (Ubuntu WSL)

```bash
cd ~/gnuradio
git apply ~/flowgraph-lantern/patches/cpp-codegen-reliability.patch
```

(Alternatively, copy the overlay files directly with `cp -r ~/flowgraph-lantern/grc/* ~/gnuradio/grc/`.)

### 4. Run the focused pytest suite (Ubuntu WSL)

Set `GR_PREFIX` to your installed GNU Radio prefix and ensure `PYTHONPATH` puts the checkout first so Python loads the patched `grc` package (if an older `gnuradio.grc` is also installed under `$GR_PREFIX`, ensure `gnuradio.grc` resolves to `~/gnuradio/grc` as well):

```bash
export GR_PREFIX=/path/to/gnuradio-prefix
export PYTHONPATH="$HOME/gnuradio:$GR_PREFIX/lib/python3.12/site-packages"
export LD_LIBRARY_PATH="$GR_PREFIX/lib${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}"

cd ~/gnuradio
python3 -m pytest \
    grc/tests/test_cpp_cmake_version.py \
    grc/tests/test_cpp_cmake_components.py \
    grc/tests/test_cpp_hb_interface.py \
    grc/tests/test_cpp_bus_ports.py \
    grc/tests/test_cpp_harness.py \
    grc/tests/test_cpp.py \
    grc/tests/test_generator.py \
    -v
```

To run the broader non-example GRC suite:

```bash
QT_QPA_PLATFORM=offscreen python3 -m pytest grc/tests \
    --ignore=grc/tests/test_qtbot.py \
    --ignore=grc/tests/resources \
    -m "not examples" -q
```

### 5. Run the live C++ verification harness (Ubuntu WSL)

```bash
cd ~/gnuradio
python3 -m grc.tests.cpp_harness --prefix "$GR_PREFIX"
```

You can also invoke the default live cases through pytest with `GRC_RUN_CPP_E2E=1 python3 -m pytest grc/tests/test_cpp_harness.py -v`, or pass `--case`, `--grc`, `--execute`, `--keep-temp`, `--json-out`, and `--text-out` (see [`grc/tests/CPP_HARNESS.md`](grc/tests/CPP_HARNESS.md)).

### 6. Optionally launch GRC through WSLg (Ubuntu WSL)

WSLg renders Linux GUI apps directly on Windows 11 when `DISPLAY` / `WAYLAND_DISPLAY` and Qt runtime dependencies are available:

```bash
"$GR_PREFIX/bin/gnuradio-companion"
```

## Verification Results

Verified on Ubuntu 24.04 (WSL2, Python 3.12.3, `/usr/bin/c++`, local GNU Radio install built without `gr-qtgui`):

| Suite | Result | Notes |
| --- | --- | --- |
| Focused C++ and generator tests | **66 passed, 1 skipped** | `test_cpp_cmake_version.py`, `test_cpp_cmake_components.py`, `test_cpp_hb_interface.py` (includes compiling, linking, and running a 2-TU consumer), `test_cpp_bus_ports.py`, `test_cpp_harness.py`, `test_cpp.py`, `test_generator.py`. Skip is opt-in `GRC_RUN_CPP_E2E=1`. |
| Live C++ verification harness | **7 passed, 0 failed, 1 skipped** | Passed: `cpp_nogui_head_null`, `cpp_hb_nogui_consumer`, `cpp_nogui_throttle2`, `cpp_hb_param_consumer`, `cpp_hb_multiport_consumer`, `cpp_hb_msg_consumer`, `cpp_bus_ports_consumer`. Skipped: `cpp_qt_gui_smoke`. |
| Non-example GRC test suite | **155 passed, 1 skipped** | Run with `QT_QPA_PLATFORM=offscreen`, excluding `test_qtbot.py`, `resources`, and `-m "not examples"`. Skip is opt-in `GRC_RUN_CPP_E2E=1`. |

`cpp_qt_gui_smoke` was **skipped** (not built or passed) because `gnuradio-qtguiConfig.cmake` was not present in the local GNU Radio installation, even though `Qt6WidgetsConfig.cmake` was installed.

## Limitations

- **Qt GUI live compilation is unverified locally:** Only CMake template rendering and `gnuradio::gnuradio-qtgui` target deduplication were tested for `cpp_qt_gui`.
- **Legacy `cpp_hb_qt_gui`:** Not modified.
- **Pre-existing C++ codegen gaps (out of scope):** `thread_safe_setters` emits commented Python lock lines and `return;`; `Block.get_cpp_value()` does not escape inner double quotes in string values; `_variable_types()` / `format_expr()` and `_blocks()` regex translations were left unchanged; `flow_graph_hb_nogui.hpp.mako` appends `_` when `id == 'top_block'`; generated `.block.yml` files emit `templates['import']` rather than `templates['imports']`; and `gr-video-sdl`'s `video_sdl` vs `video-sdl` naming mismatch was left unchanged.
