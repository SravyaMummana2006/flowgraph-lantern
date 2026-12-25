# GRC C++ Code-Generation Reliability

Fixes and a reusable end-to-end verification harness for GNU Radio Companion's (GRC) generated C++ projects, built as a standalone overlay against GNU Radio commit `ebfc0b06f4d3026565581c2e347ea56a1d6eea82`.

Existing GRC tests mostly verify that files are generated on disk. This project repairs and exercises the full path from `.grc` flowgraph through CMake configuration, compilation, linking, and optional execution.

## Architecture & Verification Pipeline

Each declarative `CaseSpec` runs inside an isolated temporary directory so checked-in `.grc` fixtures are never modified. Detailed harness flags and report schemas are documented in [`grc/tests/CPP_HARNESS.md`](grc/tests/CPP_HARNESS.md).

```mermaid
flowchart TD
    subgraph INPUT["1. Input & Case Spec"]
        GRC["GRC flowgraph (.grc)"]
        HB["Optional hier-block (.grc)"]
    end

    subgraph DEPS["2. Dependency Check"]
        CHK{"Toolchain & GNU Radio deps?"}
        SKIP["SKIPPED: missing dependency"]
    end

    subgraph GEN["3. C++ Generation (GRC)"]
        HBGEN["Generate hier-block (.hpp, .block.yml)"]
        FGGEN["Validate & generate (.hpp, .cpp, CMakeLists.txt)"]
    end

    subgraph BUILD["4. Build Pipeline"]
        CFG["CMake configure (merges -I hier flags)"]
        CMP["Compile & link (cmake --build --parallel)"]
    end

    subgraph VERIFY["5. Execution & Check"]
        DEC{"execute=True?"}
        RUN["Run binary (timeout + stdout check)"]
    end

    subgraph REPORT["6. Report Output"]
        PASS["PASSED"]
        FAIL["FAILED (first stage diagnostic)"]
        OUT["HarnessReport (text / JSON)"]
    end

    GRC --> CHK
    HB -. "if hier_block_specs set" .-> HBGEN
    CHK -- "missing" --> SKIP
    CHK -- "present" --> FGGEN
    HBGEN --> FGGEN

    FGGEN -- "ok" --> CFG
    CFG -- "ok" --> CMP
    CMP -- "ok" --> DEC
    DEC -- "yes" --> RUN
    DEC -- "no" --> PASS
    RUN -- "ok" --> PASS

    FGGEN -- "validation / gen error" --> FAIL
    HBGEN -- "error" --> FAIL
    CFG -- "error / timeout" --> FAIL
    CMP -- "error / timeout" --> FAIL
    RUN -- "error / timeout" --> FAIL

    SKIP --> OUT
    PASS --> OUT
    FAIL --> OUT

    classDef input fill:#eef2f7,stroke:#4a607a,color:#1f2d3d,stroke-width:1px;
    classDef stage fill:#e8f0fe,stroke:#3b6cc4,color:#173b7a,stroke-width:1.5px;
    classDef pass fill:#e6f4ea,stroke:#1e8e3e,color:#137333,stroke-width:1.5px;
    classDef skip fill:#fef7e0,stroke:#d98a00,color:#8a5300,stroke-width:1.5px,stroke-dasharray: 5 4;
    classDef fail fill:#fce8e6,stroke:#c5221f,color:#8c1d18,stroke-width:1.5px;
    classDef report fill:#f3f4f6,stroke:#4b5563,color:#1f2937,stroke-width:1.5px;

    class GRC,HB input;
    class CHK,DEC input;
    class HBGEN,FGGEN,CFG,CMP,RUN stage;
    class PASS pass;
    class SKIP skip;
    class FAIL fail;
    class OUT report;
```

## Summary of Fixes

| Area | Primary Files | What Changed |
| --- | --- | --- |
| CMake version argument | `grc/core/Config.py`, active `CMakeLists.txt.mako` | Added `Config.cmake_version` to emit valid `MAJOR.MINOR` versions only; omits dev git hashes, empty strings, and `0.0.0`. |
| GNU Radio `COMPONENTS` | `grc/workflows/common.py`, active `CMakeLists.txt.mako` | Added `gnuradio_components_from_links()` so `find_package(Gnuradio ...)` requests only linked targets (and omits `COMPONENTS` when empty). |
| C++17 & Qt link dedup | `grc/workflows/cpp_nogui/CMakeLists.txt.mako`, `common.py` | Bumped `cpp_nogui` to C++17 (required by `std::string_view` in `blocks_throttle2`), filtered default targets out of `extra_links`, and skipped falsy link entries before sorting. |
| Hier-block interface | `grc/workflows/cpp_hb_nogui/cpp_hier_block.py` | Matched generated `.block.yml` declarations and factory calls to `{cls}::sptr` and `{cls}::make(...)`. |
| Parameterized hier blocks | `common.py`, `cpp_hier_block.py`, `flow_graph_hb_nogui.hpp.mako` | Handled `eng_float`, `intx`, `long`, `str`, and `complex` without mutating `orig_cpp_templates` or quoting numeric defaults; emitted positional `::make(...)`, defaulted declaration arguments, and member initializers. |
| Multi-port / vector signatures | `flow_graph_hb_nogui.hpp.mako` | Replaced invalid `gr::io_signaturev(..., [...])` with `gr::io_signature::make(n, n, {...})`. |
| Message ports | `cpp_hier_block.py`, `flow_graph_hb_nogui.hpp.mako`, `common.py` | Used pad `label` as message-port ID, emitted `pmt::mp("...")` with semicolons, and quoted `GR_MESSAGE_DOMAIN` keys directly in C++ `_connections()`. |
| Multi-TU ODR safety | `flow_graph_hb_nogui.hpp.mako` | Marked out-of-class definitions (`ctor`, `dtor`, `get_*`, `set_*`, `make`) `inline` so headers link cleanly across multiple `.cpp` files. |
| Bus-port mapping (`#7069`) | `grc/workflows/common.py` | Used `zip(porta.bus_structure, portb.bus_structure)` instead of applying `porta.bus_structure` to both endpoints. |
| Verification harness | `grc/tests/cpp_harness.py`, `grc/tests/CPP_HARNESS.md` | Checks both `Qt6WidgetsConfig.cmake` and `gnuradio-qtguiConfig.cmake`, merges `-DCMAKE_CXX_FLAGS=...` with `-I<hier_dir>`, enforces timeouts, and outputs text/JSON reports. |

## Repository Structure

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

[`patches/cpp-codegen-reliability.patch`](patches/cpp-codegen-reliability.patch) is a unified diff against GNU Radio commit `ebfc0b06f4d3026565581c2e347ea56a1d6eea82` covering all 24 overlay files (`3609 insertions(+), 55 deletions(-)`): 7 modified files under `grc/core/` and `grc/workflows/`, plus the harness, `CPP_HARNESS.md`, 5 pytest modules, and 10 `.grc` fixtures.

## Setup and Running

### Prerequisites

- **For all steps:** Windows with WSL2 (Ubuntu 24.04), `git`, and Python 3 with `pytest`.
- **For the live C++ harness:** An already built and installed GNU Radio prefix containing `GnuradioConfig.cmake`, plus `cmake` and a C++17 compiler (`g++` or `clang++`).
- **For Qt GUI builds/execution (`cpp_qt_gui`):** Qt6 development packages (`Qt6WidgetsConfig.cmake`) and GNU Radio built with `gr-qtgui` (`gnuradio-qtguiConfig.cmake`).

### 1. Open Ubuntu 24.04 (Windows PowerShell)

```powershell
wsl -d Ubuntu-24.04
```

Run all remaining commands inside the Ubuntu 24.04 WSL2 shell.

### 2. Clone this repository (Ubuntu WSL)

```bash
git clone https://github.com/SravyaMummana2006/flowgraph-lantern.git ~/flowgraph-lantern
```

### 3. Clone GNU Radio (Ubuntu WSL)

```bash
git clone https://github.com/gnuradio/gnuradio.git ~/gnuradio
```

### 4. Check out the tested GNU Radio base commit (Ubuntu WSL)

```bash
cd ~/gnuradio
git checkout ebfc0b06f4d3026565581c2e347ea56a1d6eea82
```

### 5. Apply the C++ reliability changes (Ubuntu WSL)

Applying the patch places the 7 modified GRC files and 17 new harness/test/fixture files into your GNU Radio checkout so pytest and the harness run against the patched code. Choose **one** of the two methods below.

**Option A: Apply the unified patch (recommended)**

```bash
cd ~/gnuradio
git apply ~/flowgraph-lantern/patches/cpp-codegen-reliability.patch
```

**Option B: Copy the overlay files directly**

```bash
cp -r ~/flowgraph-lantern/grc/* ~/gnuradio/grc/
```

### 6. Configure runtime environment variables (Ubuntu WSL)

Set `GR_PREFIX` to your installed GNU Radio prefix. Putting `~/gnuradio` first on `PYTHONPATH` ensures Python loads the patched `grc` tree; `LD_LIBRARY_PATH` lets generated C++ binaries find the GNU Radio shared libraries at runtime.

```bash
export GR_PREFIX=/path/to/gnuradio-prefix
```

```bash
export PYTHONPATH="$HOME/gnuradio:$GR_PREFIX/lib/python3.12/site-packages"
```

```bash
export LD_LIBRARY_PATH="$GR_PREFIX/lib${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}"
```

Note: adjust `python3.12` if your GNU Radio install uses another Python version. If an older `gnuradio.grc` package is also installed under `$GR_PREFIX`, reinstall GNU Radio's Python package or alias `gnuradio.grc` to `~/gnuradio/grc` so imports use the patched checkout.

### 7. Run the focused pytest suite (Ubuntu WSL)

```bash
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

### 8. Run the broader non-example GRC test suite (Ubuntu WSL)

```bash
cd ~/gnuradio
QT_QPA_PLATFORM=offscreen python3 -m pytest grc/tests \
    --ignore=grc/tests/test_qtbot.py \
    --ignore=grc/tests/resources \
    -m "not examples" -q
```

### 9. Run the live C++ verification harness (Ubuntu WSL)

```bash
cd ~/gnuradio
python3 -m grc.tests.cpp_harness --prefix "$GR_PREFIX"
```

To run the default live cases through pytest instead:

```bash
cd ~/gnuradio
GRC_RUN_CPP_E2E=1 python3 -m pytest grc/tests/test_cpp_harness.py -v
```

See [`grc/tests/CPP_HARNESS.md`](grc/tests/CPP_HARNESS.md) for `--case`, `--grc`, `--execute`, `--keep-temp`, `--json-out`, and `--text-out`.

### 10. Optionally launch GRC via WSLg (Ubuntu WSL)

Requires WSLg (`DISPLAY` / `WAYLAND_DISPLAY`) and Qt runtime dependencies:

```bash
"$GR_PREFIX/bin/gnuradio-companion"
```

## Verification Results

Run on Ubuntu 24.04 (WSL2, Python 3.12.3, `/usr/bin/c++`, GNU Radio installed locally without `gr-qtgui`):

| Suite | Result | Details |
| --- | --- | --- |
| Focused C++ and generator tests | **66 passed, 1 skipped** | Covers CMake version/component checks, hier-block tests (including compiling, linking, and executing a 2-TU consumer), bus ports, harness contract tests, `test_cpp.py`, and `test_generator.py`. The skip is the opt-in `GRC_RUN_CPP_E2E=1` test. |
| Live C++ verification harness | **7 passed, 0 failed, 1 skipped** | Passed: `cpp_nogui_head_null`, `cpp_hb_nogui_consumer`, `cpp_nogui_throttle2`, `cpp_hb_param_consumer`, `cpp_hb_multiport_consumer`, `cpp_hb_msg_consumer`, `cpp_bus_ports_consumer`. Skipped: `cpp_qt_gui_smoke`. |
| Non-example GRC test suite | **155 passed, 1 skipped** | Run with `QT_QPA_PLATFORM=offscreen`, ignoring `test_qtbot.py` and `resources`, with `-m "not examples"`. The skip is the opt-in `GRC_RUN_CPP_E2E=1` test. |

`cpp_qt_gui_smoke` was **skipped** (not built or passed) because `gnuradio-qtguiConfig.cmake` was unavailable in the local GNU Radio installation, even though `Qt6WidgetsConfig.cmake` was installed.

## Limitations

- **Qt GUI live compilation is unverified:** Only CMake template rendering and `gnuradio::gnuradio-qtgui` deduplication were tested for `cpp_qt_gui`.
- **Legacy `cpp_hb_qt_gui`:** Not modified.
- **Pre-existing out-of-scope issues:** `thread_safe_setters` emits commented Python lock lines and `return;`; `Block.get_cpp_value()` does not escape inner double quotes in strings; `_variable_types()` / `format_expr()` and `_blocks()` regex translations are unchanged; `flow_graph_hb_nogui.hpp.mako` appends `_` when `id == 'top_block'`; generated `.block.yml` files emit `templates['import']` rather than `templates['imports']`; and `gr-video-sdl`'s `video_sdl` vs `video-sdl` mismatch is unchanged.
