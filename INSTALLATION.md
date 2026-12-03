# PipeFrame - Installation & Publishing Guide

Complete guide for installing, developing, and publishing PipeFrame.

**Author:** Dr. Yasser Mustafa  
**Email:** yasser.mustafan@gmail.com  
**Repository:** https://github.com/Yasser03/pipeframe

---

## 📥 For Users: Installing PipeFrame

### Basic Installation

Requires Python 3.10+, pandas 2.0+ (pandas 3 supported) and numpy 1.23+.

```bash
# Install from PyPI
pip install pipeframe
uv add pipeframe                  # in a uv-managed project

# With all optional dependencies
pip install pipeframe[all]

# With specific features
pip install pipeframe[excel]      # Excel support
pip install pipeframe[parquet]    # Parquet files
pip install pipeframe[sql]        # SQL databases
pip install pipeframe[plot]       # Visualization
```

### Install from Source

```bash
# Clone the repository
git clone https://github.com/Yasser03/pipeframe.git
cd pipeframe

# Create .venv with an editable install and the dev tools
uv sync
```

### Verify Installation

```python
import pipeframe
print(pipeframe.__version__)  # e.g. 0.3.0
```

```bash
# Run the quickstart from a source checkout
uv run python examples/quickstart.py
```

---

## 🔧 For Developers: Setting Up Development Environment

### 1. Fork and Clone

```bash
# Fork on GitHub, then:
git clone https://github.com/YOUR_USERNAME/pipeframe.git
cd pipeframe
```

### 2. Install uv and Sync

```bash
curl -LsSf https://astral.sh/uv/install.sh | sh     # see docs.astral.sh/uv for Windows
uv sync                                             # package + test + lint tools
uv sync --all-extras --group notebooks              # everything, incl. JupyterLab
```

`uv sync` creates `.venv` and installs the exact versions pinned in
`uv.lock`. Prefix commands with `uv run`; there is no need to activate the environment.

### 3. Set Up Pre-commit Hooks

```bash
uv run pre-commit install
```

### 4. Run Tests

```bash
uv run pytest                                  # all tests
uv run pytest --cov --cov-report=html          # with coverage
uv run pytest tests/test_basic.py -v           # one file
uv run --python 3.14 pytest                    # another Python version
```

### 5. Code Quality Checks

```bash
uv run ruff check --fix .      # lint + import sorting
uv run ruff format .           # format
uv run mypy                    # type check
```

---

## 📦 Building the Package

### Local Build

```bash
uv build

# This creates:
# - dist/pipeframe-<version>-py3-none-any.whl
# - dist/pipeframe-<version>.tar.gz
```

### Test the Build

```bash
# Import the wheel in a throwaway environment
uv run --isolated --no-project --with dist/*.whl \
    python -c "import pipeframe; print(pipeframe.__version__)"
```

---

## 🚀 Publishing to PyPI

### Recommended: GitHub Release (Trusted Publishing)

`.github/workflows/publish.yml` builds with `uv build` and uploads with PyPI
[Trusted Publishing](https://docs.pypi.org/trusted-publishers/). No API token
is stored anywhere. One-time setup on PyPI: *Manage project → Publishing → Add
a GitHub publisher* (owner `Yasser03`, repository `pipeframe`, workflow
`publish.yml`).

```bash
gh release create v0.3.0 --title "PipeFrame v0.3.0" --notes-file CHANGELOG.md
```

### Manual Upload

```bash
uv build
uv publish --index testpypi       # needs a [[tool.uv.index]] entry named testpypi
uv publish                        # PyPI; prompts for a token, or use UV_PUBLISH_TOKEN
```

### Publishing Checklist

Before publishing, ensure:

- [ ] Version bumped: `uv version --bump minor` (updates `pyproject.toml`; `pipeframe.__version__` reads it)
- [ ] CHANGELOG.md updated with release notes
- [ ] All tests passing: `uv run pytest`
- [ ] Lint and format clean: `uv run ruff check . && uv run ruff format --check .`
- [ ] Documentation updated
- [ ] README.md reviewed
- [ ] LICENSE file present
- [ ] Git tagged: `git tag v0.3.0 && git push --tags`

---

## 🏷️ Version Management

### Semantic Versioning

PipeFrame uses semantic versioning (MAJOR.MINOR.PATCH):

- **MAJOR** (0.x.x → 1.0.0): Breaking changes
- **MINOR** (0.2.x → 0.3.0): New features, backward compatible
- **PATCH** (0.2.0 → 0.2.1): Bug fixes

### Update Version

1. **Bump the version** (the single source of truth is `pyproject.toml`):
   ```bash
   uv version --bump minor        # 0.3.0 -> 0.4.0, also refreshes uv.lock
   ```

2. **Update CHANGELOG.md:**
   ```markdown
   ## [0.4.0] - YYYY-MM-DD
   ### Added
   - New feature description
   ```

3. **Commit and tag:**
   ```bash
   git add .
   git commit -m "Bump version to 0.4.0"
   git tag v0.4.0
   git push && git push --tags
   ```

---

## 🤖 Automated Publishing (GitHub Actions)

### Publish on Release

The package is published automatically when a GitHub release is created (see
*Trusted Publishing* above):

```bash
gh release create v0.4.0 --title "PipeFrame v0.4.0" --notes "Release notes here"
```

`.github/workflows/publish.yml` will:
- Build the sdist and wheel with `uv build`
- Smoke-test the wheel
- Upload to PyPI via Trusted Publishing

Every push and pull request also runs `.github/workflows/tests.yml`. It runs ruff,
mypy, and pytest on Python 3.10 - 3.14 and on Windows and macOS, plus a job that
uses the lowest supported pandas and numpy.

---

## 📚 Documentation

The documentation is Markdown (`README.md`, `docs/API.md`, `wiki-content/`).
The notebooks in `examples/` need the notebooks group:

```bash
uv sync --group notebooks
uv run jupyter lab examples/tutorial.ipynb
```

### Deploy Documentation

Documentation can be hosted on:
- **Read the Docs**: https://readthedocs.org (recommended)
- **GitHub Pages**: Use `gh-pages` branch
- **GitLab Pages**: Use `.gitlab-ci.yml`

---

## 🧪 Testing Strategy

### Running Tests

```bash
# All tests
uv run pytest

# With coverage
uv run pytest --cov --cov-report=html
# View coverage: open htmlcov/index.html

# Specific module
uv run pytest tests/test_basic.py

# Specific test
uv run pytest tests/test_basic.py::TestDataFrame::test_create_dataframe

# Verbose output / stop on first failure
uv run pytest -v -x
```

The suite contains:

- unit tests (`tests/test_*.py`);
- property-based tests with Hypothesis (`tests/test_properties.py`);
- security tests listing known expression-escape attempts (`tests/test_security.py`).

pandas `FutureWarning`s are treated as errors.

### Writing Tests

```python
# tests/test_feature.py
import pytest
from pipeframe import DataFrame, filter

class TestNewFeature:
    def test_feature_works(self):
        """Test the feature works correctly."""
        df = DataFrame({'x': [1, 2, 3]})
        result = df >> new_feature()
        assert len(result) > 0

    def test_feature_error(self):
        """Test error handling."""
        df = DataFrame({'x': [1, 2, 3]})
        with pytest.raises(ValueError):
            df >> new_feature(invalid_param=True)
```

---

## 🔍 Troubleshooting

### Common Issues

**Issue: `uv sync` fails with "lockfile needs to be updated"**
```bash
uv lock          # pyproject.toml changed; regenerate uv.lock and commit it
```

**Issue: Import errors after install**
```bash
uv sync --reinstall-package pipeframe
```

**Issue: Optional feature missing (Excel, Parquet, SQL, plots)**
```bash
uv sync --extra parquet          # or: pip install "pipeframe[parquet]"
```

**Issue: Version conflicts**
```bash
rm -rf .venv && uv sync          # rebuild the environment from uv.lock
```

---

## 📞 Getting Help

- **Issues**: https://github.com/Yasser03/pipeframe/issues
- **Discussions**: https://github.com/Yasser03/pipeframe/discussions
- **Email**: yasser.mustafan@gmail.com

---

## 🎯 Quick Reference

```bash
# Development workflow
git clone https://github.com/Yasser03/pipeframe.git
cd pipeframe
uv sync                                         # environment
uv run pytest                                   # tests
uv run ruff check --fix . && uv run ruff format .   # lint + format

# Publishing workflow
uv version --bump minor                         # 1. bump version
# 2. Update CHANGELOG.md
git commit -am "Release v0.4.0" && git tag v0.4.0   # 3. commit and tag
git push && git push --tags
gh release create v0.4.0                        # 4. CI builds and publishes
```

---

**Maintained by Dr. Yasser Mustafa**

*Built with ❤️ for the data science community*
