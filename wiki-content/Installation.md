# Installation Guide

## Requirements

- Python 3.10 or higher (3.10 - 3.14 are tested)
- pandas 2.0 or higher (pandas 3 is supported) and numpy 1.23 or higher
- pip or [uv](https://docs.astral.sh/uv/)

## Basic Installation

Install PipeFrame using pip:

```bash
pip install pipeframe
```

Or add it to a [uv](https://docs.astral.sh/uv/)-managed project:

```bash
uv add pipeframe
```

That's it! You're ready to use PipeFrame.

## Verify Installation

```python
import pipeframe
print(pipeframe.__version__)  # e.g. 0.3.0
```

## Optional Dependencies

PipeFrame supports optional features through extra dependencies:

### Excel Support

```bash
pip install pipeframe[excel]
```

Includes: `openpyxl`, `xlrd`

With uv, use `uv add "pipeframe[excel]"` for this and the other extras.

### Parquet Support

```bash
pip install pipeframe[parquet]
```

Includes: `pyarrow`

### SQL Support

```bash
pip install pipeframe[sql]
```

Includes: `sqlalchemy`

### Plotting Support

```bash
pip install pipeframe[plot]
```

Includes: `matplotlib` (needed by the `plot()` verb), `seaborn`, `plotnine`

### All Optional Dependencies

```bash
pip install pipeframe[all]
```

## Development Installation

For contributing to PipeFrame:

```bash
# Clone the repository
git clone https://github.com/Yasser03/pipeframe.git
cd pipeframe

# Create .venv with an editable install plus test and lint tools (needs uv)
uv sync

# Check everything works
uv run pytest
```

See [Contributing](Contributing) for the full workflow (ruff, mypy, pre-commit).

## Upgrading

To upgrade to the latest version:

```bash
pip install --upgrade pipeframe
# or, in a uv project
uv lock --upgrade-package pipeframe && uv sync
```

## Uninstalling

```bash
pip uninstall pipeframe
```

## Troubleshooting

### Import Error

If you get an import error, make sure pipeframe is installed:

```bash
pip list | grep pipeframe
```

### Version Conflicts

If you have dependency conflicts, try creating a fresh virtual environment:

```bash
python -m venv fresh_env
source fresh_env/bin/activate
pip install pipeframe
```

### Windows-Specific Issues

On Windows, if you encounter path issues, try:

```bash
python -m pip install pipeframe
```

## Next Steps

- [Quick Start Guide](Quick-Start) - Learn the basics
- [Examples](Examples) - See PipeFrame in action
- [API Reference](API-Reference) - Explore all functions
