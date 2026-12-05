# Contributing to PipeFrame

First off, thank you for considering contributing to PipeFrame! It's people like you that make PipeFrame such a great tool for the data science community.

---

## 🌟 Ways to Contribute

### 🐛 Report Bugs

Found a bug? Please open an issue with:
- Clear, descriptive title
- Steps to reproduce
- Expected vs actual behavior
- Code samples
- Environment details (Python version, OS, pipeframe version)

### 💡 Suggest Features

Have an idea? We'd love to hear it! Include:
- Use case description
- Proposed API (how it would work)
- Example code showing the feature
- Why it would be useful

### 📝 Improve Documentation

Help others learn PipeFrame:
- Fix typos or clarify explanations
- Add examples
- Create tutorials
- Improve docstrings

### 🔧 Submit Code

Ready to code? Awesome! See development setup below.

---

## 🚀 Development Setup

### 1. Fork and Clone

```bash
# Fork the repository on GitHub, then:
git clone https://github.com/YOUR_USERNAME/pipeframe.git
cd pipeframe
```

### 2. Install uv

PipeFrame is managed with [uv](https://docs.astral.sh/uv/). It installs Python,
creates the virtual environment and keeps `uv.lock` in sync.

```bash
curl -LsSf https://astral.sh/uv/install.sh | sh     # macOS / Linux
# Windows: powershell -c "irm https://astral.sh/uv/install.ps1 | iex"
```

### 3. Create the Development Environment

```bash
uv sync                          # .venv with the package (editable) + test & lint tools
uv sync --group notebooks        # optionally add JupyterLab + matplotlib for the tutorials
uv sync --all-extras             # optionally add Excel / Parquet / SQL / plotting support
```

Run any command inside the environment with `uv run <command>`; there is no
need to activate it. To try another Python version: `uv run --python 3.10 pytest`.

### 4. Set Up Pre-commit Hooks

```bash
uv run pre-commit install        # ruff + lockfile checks on every commit
```

---

## 🔨 Development Workflow

### 1. Create a Branch

```bash
git checkout -b feature/your-feature-name
# or
git checkout -b fix/issue-number-description
```

### 2. Make Changes

Follow these guidelines:
- Write clear, readable code
- Add docstrings (Google style)
- Include type hints
- Add tests for new features
- Update documentation

### 3. Run Tests

```bash
# Run all tests
uv run pytest

# Run with coverage
uv run pytest --cov --cov-report=html

# Run a specific test
uv run pytest tests/test_verbs.py::test_compose_reusable_pipeline

# Check the lowest supported dependency versions (pandas 2.0, numpy 1.23)
uv venv --python 3.10 .venv-lowest
VIRTUAL_ENV=.venv-lowest uv pip install --resolution lowest-direct -e . --group test
.venv-lowest/bin/pytest
```

pytest turns pandas `FutureWarning`s into errors, so new code must not rely on
deprecated pandas behaviour.

### 4. Lint, Format and Type-check

```bash
uv run ruff check --fix .     # lint + import sorting (replaces flake8 and isort)
uv run ruff format .          # formatting (replaces black)
uv run mypy                   # type check
```

### Managing Dependencies

```bash
uv add "pyarrow>=12" --optional parquet     # runtime extra
uv add --group test pytest-xdist             # development-only tool
uv lock --upgrade-package pandas             # refresh one locked package
```

Always commit `pyproject.toml` and `uv.lock` together.

### 5. Commit Changes

```bash
git add .
git commit -m "feat: add amazing new feature"
```

**Commit Message Format:**
- `feat:` New feature
- `fix:` Bug fix
- `docs:` Documentation changes
- `test:` Test additions/changes
- `refactor:` Code refactoring
- `perf:` Performance improvements
- `chore:` Maintenance tasks

### 6. Push and Create PR

```bash
git push origin feature/your-feature-name
```

Then create a Pull Request on GitHub with:
- Clear description of changes
- Link to related issues
- Screenshots/examples if applicable

---

## 📋 Code Style Guide

### Python Style

- Follow PEP 8. `ruff format` handles formatting (line length: 100).
- `ruff check` handles linting and import sorting. The configuration is in `pyproject.toml`.
- Type hints are required for public APIs.
- New verbs should return `Verb` objects. Use the `@verb` decorator, or follow `pipeframe/verbs/manipulate.py`.
- New string-expression features must go through `pipeframe/core/expressions.py`.
  Add escape attempts to `tests/test_security.py`.

### Docstrings

Use Google style:

```python
def awesome_function(param1: str, param2: int = 0) -> DataFrame:
    """
    Brief description of what this does.

    More detailed explanation if needed. Can span multiple
    lines and include usage notes.

    Args:
        param1: Description of param1
        param2: Description of param2. Defaults to 0.

    Returns:
        Description of return value

    Raises:
        ValueError: When param1 is empty

    Examples:
        >>> result = awesome_function("hello", 42)
        >>> print(result)
    """
    pass
```

### Type Hints

```python
from typing import Any, List, Optional, Union
from pipeframe.core.dataframe import DataFrame

def process_data(
    df: Union[DataFrame, pd.DataFrame],
    columns: Optional[List[str]] = None,
    **kwargs: Any
) -> DataFrame:
    ...
```

---

## 🧪 Testing Guidelines

### Writing Tests

```python
import pytest
from pipeframe import DataFrame, filter, define

class TestDataFrame:
    def test_filter_basic(self):
        """Test basic filtering functionality."""
        df = DataFrame({'x': [1, 2, 3, 4]})
        result = df >> filter('x > 2')
        assert len(result) == 2

    def test_filter_empty_result(self):
        """Test filtering that returns no rows."""
        df = DataFrame({'x': [1, 2, 3]})
        result = df >> filter('x > 10')
        assert len(result) == 0

    def test_filter_invalid_column(self):
        """Test error handling for invalid column."""
        df = DataFrame({'x': [1, 2, 3]})
        with pytest.raises(PipeFrameColumnError):
            df >> filter('y > 2')
```

### Test Organization

- One test file per module
- Test classes for related tests
- Clear test names describing what's tested
- Test both success and error cases
- Test edge cases

---

## 📚 Documentation Guidelines

### README Updates

- Keep examples simple and focused
- Ensure all code examples actually work
- Update table of contents if adding sections

### API Documentation

- Every public function/class needs docstring
- Include parameters, returns, raises
- Add usage examples
- Note any security considerations

### Agent Skill

- `skills/pipeframe/` teaches AI coding agents to use PipeFrame. When a user-facing verb,
  argument or behaviour changes, update it too: `SKILL.md` for the common rules,
  `references/` for signatures and details
- Its Python blocks run in `tests/test_skill.py`, in order, in a fresh namespace, so
  keep each file's examples self-contained

### Tutorial Notebooks

- Start simple, build complexity
- Explain the "why" not just "how"
- Include real-world examples
- Test all code cells

---

## 🔍 Code Review Process

### What We Look For

- ✅ Tests pass
- ✅ `ruff check`, `ruff format --check` and `mypy` pass
- ✅ Type hints present
- ✅ Docstrings complete
- ✅ No breaking changes (or clearly documented)
- ✅ Performance impact considered
- ✅ Security implications reviewed

### Review Timeline

- Initial response: Within 2 days
- Full review: Within 1 week
- Revisions: As needed

---

## 🎯 Priority Areas

We especially welcome contributions in:

1. **Performance Optimization**
   - Profiling and benchmarking
   - Vectorization improvements
   - Memory efficiency

2. **Additional Verbs**
   - Join operations
   - Window functions
   - Time series helpers

3. **Backend Support**
   - Polars integration
   - DuckDB support
   - Arrow format

4. **Documentation**
   - More examples
   - Video tutorials
   - Translation

5. **Testing**
   - Edge case coverage
   - Performance tests
   - Integration tests

---

## 💬 Communication

### Getting Help

- **GitHub Discussions**: Ask questions, share ideas
- **Issues**: Bug reports, feature requests
- **Email**: yasser.mustafan@gmail.com

### Proposing Major Changes

For substantial changes:
1. Open an issue first
2. Discuss the approach
3. Get feedback before coding
4. Then submit PR

---

## 📜 License

By contributing, you agree that your contributions will be licensed under the MIT License.

---

## 🙏 Recognition

Contributors are recognized in:
- README.md contributors section
- Release notes
- Annual contributor highlight

---

## ❓ Questions?

Don't hesitate to ask! We're here to help:
- Open a discussion on GitHub
- Email: yasser.mustafan@gmail.com
- Tag @Yasser03 in issues

Thank you for making PipeFrame better! 🎉
