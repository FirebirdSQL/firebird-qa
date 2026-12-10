# coding:utf-8

# Common functions for all gstat tests

import pytest
import re
from typing import Literal


class Helpers:

    @staticmethod
    def get_metric(data: str, table: str, metric: str, tablespace: str = 'PUBLIC') -> int:
        table = f'\\"{tablespace}\\"\\.\\"{table}\\"'
        pattern = re.compile(
            f'^{table}.*\\n(^\\s+.*\\n)*?\\s+(?:[\\s\\w\\d.:]+, )*?{metric}: (\\d+\\.?\\d*)', flags=re.M)
        result = pattern.search(data)
        if result:
            return float(result.group(2))
        else:
            return

    @staticmethod
    def get_full_stat(data: str, start: str, target: Literal['table', 'text'] = 'text', tablespace: str = 'PUBLIC') -> str:
        if target == 'table':
            start = f'\\"{tablespace}\\"\\.\\"{start}\\"'

        pattern = re.compile(f'^{start}.*\\n((^.*\\n)*)^Gstat completion', flags=re.M)
        result = pattern.search(data)
        if result:
            return result.group(1)
        else:
            return


@pytest.fixture
def gstat_helpers():
    return Helpers
