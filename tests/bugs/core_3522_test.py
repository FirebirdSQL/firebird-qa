#coding:utf-8

"""
ID:          issue-3879
ISSUE:       https://github.com/FirebirdSQL/firebird/issues/3879
TITLE:       SIMILAR TO: inconsistent behaviour when using % with quantifiers (CORE-3522)
DESCRIPTION:
    The report: '%' followed by '?' was accepted while '%' followed by '*', '+' or '{n,m}' was refused as an
    invalid pattern - the four should behave the same. Test runs the four forms, each must be refused with
    "Invalid SIMILAR TO pattern", and a plain '%' as a control so a broken pattern parser can't pass.
NOTES:
    [07.12.2026] andrevanzuydam
        Confirmed the inconsistency on 3.0.14.33856: 'a%?' gives a match, the other three are refused.
        Consistent since 4.0.0 (28e18749ff, the reimplementation of SIMILAR TO on re2).
        Checked on 4.0.7.3271, 5.0.4.1812, 6.0.0.2550-427c899.
    [28.12.2026] pzotov
        Checked on 6.0.0.2626-1e3faa8; 5.0.5.2084-e26b265; 4.0.8.3400-572294c
"""

import pytest
from firebird.qa import *

db = db_factory()

test_script = """
    set list on;
    select 1 as control from rdb$database where 'abc' similar to 'a%';
    select 1 as q_question from rdb$database where 'abc' similar to 'a%?';
    select 1 as q_star from rdb$database where 'abc' similar to 'a%*';
    select 1 as q_plus from rdb$database where 'abc' similar to 'a%+';
    select 1 as q_braces from rdb$database where 'abc' similar to 'a%{1,2}';
"""

act = isql_act('db', test_script, substitutions = [('[ \t]+', ' ')])

expected_stdout = """
    CONTROL 1
    Statement failed, SQLSTATE = 42000
    Invalid SIMILAR TO pattern
    Statement failed, SQLSTATE = 42000
    Invalid SIMILAR TO pattern
    Statement failed, SQLSTATE = 42000
    Invalid SIMILAR TO pattern
    Statement failed, SQLSTATE = 42000
    Invalid SIMILAR TO pattern
"""

@pytest.mark.version('>=4.0')
def test_1(act: Action):
    act.expected_stdout = expected_stdout
    act.execute(combine_output = True)
    assert act.clean_stdout == act.clean_expected_stdout
