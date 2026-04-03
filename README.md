# PlantUML Rust Golden Test Infrastructure

This directory contains a comprehensive golden test infrastructure for validating the PlantUML Rust implementation against the reference Java implementation.

## Directory Structure

```
tests-golden/
├── golden/                    # Test data organized by diagram type
│   ├── activity/              # Activity diagrams
│   │   ├── inputs/            # .puml source files
│   │   └── expected/          # Reference SVG outputs from Java PlantUML
│   ├── class/                 # Class diagrams
│   ├── sequence/              # Sequence diagrams
│   ├── state/                 # State diagrams
│   ├── usecase/               # Use case diagrams
│   ├── component/             # Component diagrams
│   ├── deployment/            # Deployment diagrams
│   ├── object/                # Object diagrams
│   ├── timing/                # Timing diagrams
│   ├── ditaa/                 # Ditaa diagrams
│   ├── gantt/                 # Gantt charts
│   ├── json/                  # JSON diagrams
│   ├── mindmap/               # Mindmap diagrams
│   ├── network/               # Network diagrams
│   ├── yaml/                  # YAML diagrams
│   └── preprocessor/           # Preprocessor tests
├── build/                     # Build outputs (gitignored)
│   └── test/                  # Test outputs
│       ├── {type}/            # Rust-generated SVGs per diagram type
│       └── reports/           # JSON test reports
├── scripts/                   # Utility scripts
├── config.yaml                # Configuration file
├── pyproject.toml             # Python project configuration
├── plantuml_runner.py         # Main test runner script
└── README.md                  # This file
```

## Prerequisites

- Python 3.10+
- Java Runtime Environment (JRE) 8+
- PlantUML JAR file (default: `/usr/share/plantuml/plantuml.jar`)
- Rust toolchain (for the implementation being tested)

## Installation

1. Create a virtual environment:
   ```bash
   cd tests-golden
   python -m venv .venv
   source .venv/bin/activate  # On Windows: .venv\Scripts\activate
   ```

2. Install dependencies:
   ```bash
   pip install -e .
   ```

## Usage

The `plantuml_runner.py` script provides several subcommands:

### Generate Expected SVGs

Generate reference SVG files from PlantUML sources using the Java implementation:

```bash
python plantuml_runner.py generate
python plantuml_runner.py generate --type class  # Only for a specific type
python plantuml_runner.py generate --verbose     # Verbose output
```

### Compare Outputs

Compare Rust-generated SVGs against expected outputs:

```bash
python plantuml_runner.py compare
python plantuml_runner.py compare --type sequence  # Only for a specific type
python plantuml_runner.py compare --fail-fast      # Stop on first failure
```

### Full Test Pipeline

Run the complete test pipeline (generate + compare + report):

```bash
python plantuml_runner.py test
python plantuml_runner.py test --type activity --verbose
python plantuml_runner.py test --output reports/  # Custom report directory
```

### Fetch Sample Diagrams

Download sample diagrams from PlantUML examples repository:

```bash
python plantuml_runner.py fetch-samples
python plantuml_runner.py fetch-samples --type class --count 5
```

### Initialize Test Repository

Clone the PlantUML test repository:

```bash
python plantuml_runner.py init
python plantuml_runner.py init --repo-url https://github.com/...
```

### Clean Build Directory

Remove all build outputs:

```bash
python plantuml_runner.py clean
```

## Configuration

Edit `config.yaml` to customize:

- Paths to PlantUML JAR and Rust binary
- Diagram types to test
- Comparison settings (tolerance, ignore attributes)
- Output directories

Example configuration:

```yaml
paths:
  plantuml_jar: /usr/share/plantuml/plantuml.jar
  rust_binary: ../target/release/plantuml-rust
  golden_dir: ./golden
  build_dir: ./build

diagram_types:
  - activity
  - class
  - sequence
  # ...

comparison:
  tolerance: 0.0
  ignore_whitespace: true
  ignore_attributes:
    - "width"
    - "height"
```

## Test Reports

Test results are output as JSON reports in `build/test/reports/`:

```json
{
  "timestamp": "2026-04-03T12:00:00Z",
  "summary": {
    "total": 100,
    "passed": 95,
    "failed": 5,
    "skipped": 0
  },
  "results": [
    {
      "name": "activity/basic",
      "status": "passed",
      "type": "activity",
      "duration_ms": 42
    }
  ]
}
```

## Adding New Tests

1. Add a `.puml` file to `golden/{type}/inputs/`
2. Run `python plantuml_runner.py generate --type {type}`
3. Run the Rust implementation to generate output to `build/test/{type}/`
4. Run `python plantuml_runner.py compare` to validate

## CI Integration

Example GitHub Actions workflow:

```yaml
- name: Run Golden Tests
  run: |
    cd tests-golden
    pip install -e .
    python plantuml_runner.py test --output reports/
    
- name: Upload Test Reports
  uses: actions/upload-artifact@v4
  with:
    name: test-reports
    path: tests-golden/build/test/reports/
```

## License

This test infrastructure is part of the plantuml-rust project.
