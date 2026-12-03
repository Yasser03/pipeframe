"""Expression validation: known escape routes must fail, normal expressions must work."""

import os

import numpy as np
import pytest

from pipeframe import DataFrame, case_when, define, filter, group_by, if_else, summarize
from pipeframe.exceptions import PipeFrameExpressionError


@pytest.fixture
def df() -> DataFrame:
    return DataFrame({"x": [1, 2, 3], "y": [4.0, 5.0, 6.0], "g": ["a", "b", "a"]})


ESCAPES = [
    # module traversal to os (worked before 0.3.0)
    "pd.io.common.os.getcwd()",
    "np.lib.format.os.getcwd()",
    # pickle / file I/O
    "pd.read_pickle('payload.pkl')",
    "pd.read_csv('/etc/passwd')",
    "np.load('payload.npy', allow_pickle=True)",
    "np.fromfile('/etc/passwd')",
    "x.to_pickle('out.pkl')",
    "x.to_csv('out.csv')",
    "x.to_string(buf='out.txt')",
    "x.values.tofile('out.bin')",
    "x.plot()",
    # dunder / introspection
    "x.__class__",
    "np.ndarray.__subclasses__()",
    "__import__('os').system('true')",
    "x.__array_interface__",
    # nested evaluation and global state
    "pd.eval('1 + 1')",
    "x.to_frame().query('x > 1')",
    "pd.set_option('display.max_rows', 1)",
    # builtins
    "exec('print(1)')",
    "eval('1')",
    "open('/etc/passwd')",
    "getattr(x, 'sum')()",
    # code constructs
    "np.sum([i for i in x])",
    "np.sum(i for i in x)",
    "np.vectorize(lambda v: v)(x)",
]


@pytest.mark.parametrize("expression", ESCAPES)
def test_define_blocks_escapes(df, expression):
    with pytest.raises(PipeFrameExpressionError):
        df >> define(bad=expression)


@pytest.mark.parametrize(
    "condition",
    [
        "@pd.io.common.os.getcwd() == ''",
        "x.__class__ == 1",
        "x.to_pickle('out.pkl') == 1",
    ],
)
def test_filter_blocks_escapes(df, condition):
    with pytest.raises(PipeFrameExpressionError):
        df >> filter(condition)


def test_if_else_and_case_when_block_escapes(df):
    with pytest.raises(PipeFrameExpressionError):
        df >> define(z=if_else("x.__class__ == 1", 1, 0))
    with pytest.raises(PipeFrameExpressionError):
        df >> define(z=case_when(("x.to_csv('f') == 1", 1)))


def test_summarize_blocks_escapes(df):
    with pytest.raises(PipeFrameExpressionError):
        df >> group_by("g") >> summarize(v="sum(x.__class__)")


def test_at_variables_must_be_data(df):
    with pytest.raises(PipeFrameExpressionError, match="must refer to a data value"):
        df >> filter("x > @os")  # a module
    helper = len
    with pytest.raises(PipeFrameExpressionError, match="must refer to a data value"):
        df >> define(z="@helper")


def test_module_proxies_hide_private_and_io(df):
    with pytest.raises(PipeFrameExpressionError):
        df >> define(z="np.random.mtrand")  # a submodule that is not allow-listed
    assert os.getcwd()  # sanity: nothing above ran os functions


@pytest.mark.parametrize(
    ("expression", "expected"),
    [
        ("x + y", [5.0, 7.0, 9.0]),
        ("abs(x - 2)", [1, 0, 1]),
        ("np.log(np.exp(x))", [1.0, 2.0, 3.0]),
        ("np.where(x > 1, 'big', 'small')", ["small", "big", "big"]),
        ("pd.Series(x).rank()", [1.0, 2.0, 3.0]),
        ("x.to_numpy() * 1", [1, 2, 3]),
        ("g.str.upper()", ["A", "B", "A"]),
        ("`x` + 1", [2, 3, 4]),
        ("g + '@' + g.str.upper()", ["a@A", "b@B", "a@A"]),  # Python fallback for strings
        ("np.log(abs(x - 2) + 1)", [np.log(2), 0.0, np.log(2)]),  # pandas.eval math names
    ],
)
def test_normal_expressions_still_work(df, expression, expected):
    result = (df >> define(z=expression))["z"].to_list()
    assert (
        result == pytest.approx(expected) if isinstance(expected[0], float) else result == expected
    )


def test_backtick_columns_and_string_literals():
    df = DataFrame({"unit price": [2.0, 3.0], "email": ["a@b.com", "c@d.com"]})
    out = df >> define(total="`unit price` * 2") >> filter("email == 'a@b.com'")
    assert out["total"].to_list() == [4.0]


def test_random_submodule_allowed(df):
    out = df >> define(r="np.random.default_rng(0).normal(size=3)")
    assert np.isfinite(out["r"].to_numpy()).all()


@pytest.mark.parametrize(
    "expression",
    ["g.__class__ + 'x'", "g.to_pickle('out.pkl') + 'x'", "pd.io.common.os.sep + g"],
)
def test_string_fallback_is_validated_too(df, expression):
    with pytest.raises(PipeFrameExpressionError):
        df >> define(z=expression)
