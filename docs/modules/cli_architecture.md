# Phase 1: Anka CLI Modular Architecture Specification

> **Subsystem**: Product CLI & DevEx Platform  
> **Module Path**: `anka/cli/`  
> **Role**: Chief Product Architect & DevEx Lead

---

## 1. Overview & Directory Tree

The CLI architecture has been refactored from a single-file script into a production-grade, modular package structure capable of scaling to 100+ commands:

```
anka/cli/
├── __init__.py
├── main.py               # Typer CLI entrypoint & subcommand dispatcher
├── config/               # Configuration manager & anka.yaml parser
│   ├── __init__.py
│   └── manager.py
├── themes/               # Cyber-themed UI palette engine
│   ├── __init__.py
│   └── palettes.py
├── context/              # Workspace & Git intelligence auto-detector
│   ├── __init__.py
│   └── detector.py
├── intent/               # Natural language prompt intent classifier
│   ├── __init__.py
│   └── classifier.py
└── ui/                   # Rich panels, process trees, and gauges
    ├── __init__.py
    └── rich_renderers.py
```

---

## 2. Core Architectural Components

### 1. `ConfigManager` (`anka/cli/config/manager.py`)
Parses `anka.yaml` across global (`~/.anka/anka.yaml`), workspace (`./.anka.yaml`), and environment variable overrides using Pydantic validation models.

### 2. `ThemeEngine` (`anka/cli/themes/palettes.py`)
Provides cyber-themed (`anka_cyber`) and dark-themed (`anka_dark`) color schemes for Rich UI panels and Textual TUI widgets.

### 3. `WorkspaceDetector` (`anka/cli/context/detector.py`)
Automatically detects Git branch, workspace status (`clean`/`dirty`), primary programming language (Python, TypeScript, Rust, Go), and infrastructure markers (Docker, K8s, CI/CD).

### 4. `NaturalLanguageIntentClassifier` (`anka/cli/intent/classifier.py`)
Classifies un-prefixed natural language prompts into structured CLI command groups (`fix`, `review`, `explain`, `refactor`, `generate`, `benchmark`, `doctor`).

### 5. `RichUIRenderer` (`anka/cli/ui/rich_renderers.py`)
Renders Rich panels displaying workspace state, active model name, remaining dollar budget, active PID table, and agent tree topologies.

---

## 3. Verification

Ran test suite (`python3 run_tests.py`):
```
--- PHASE 1: CLI ARCHITECTURE REDESIGN TESTS ---
✓ test_config_manager passed
✓ test_theme_engine passed
✓ test_workspace_detector passed
✓ test_intent_classifier passed
```
