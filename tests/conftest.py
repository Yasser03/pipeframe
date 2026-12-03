"""Shared fixtures."""

import pandas as pd
import pytest

from pipeframe import DataFrame


@pytest.fixture
def employees() -> DataFrame:
    return DataFrame(
        {
            "name": ["Alice", "Bob", "Charlie", "Diana", "Eve", "Frank"],
            "dept": ["Eng", "Sales", "Eng", "Sales", "Eng", "HR"],
            "age": [25, 32, 37, 29, 41, 50],
            "salary": [50_000, 65_000, 72_000, 58_000, 85_000, 61_000],
        }
    )


@pytest.fixture
def employees_pd(employees: DataFrame) -> pd.DataFrame:
    return employees.to_pandas()
