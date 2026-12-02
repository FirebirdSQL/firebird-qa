#coding:utf-8

"""
ID:          issue-5830
ISSUE:       5830
TITLE:       Use exception instead bugcheck for EVL_expr
DESCRIPTION:
NOTES:
    [19.06.2018] pzotov
    Ability to use nested aggregate looks strange.
    Query like here can not be run in MS SQL or Postgress.
    Sent letters to dimitr, 19.06.2018.

    [02.12.2026] pzotov
    DISABLED execution on 5.x and 6.x because following commits cause fail now:
        5x: 361e0024d93e34b5fe92c396a3ea3d2d28234a82
        6x: 61cce64a4ae7a1c3abaf3928093bbd2221a94040
        // Attempt to fix #8012: SELECT crashes the server
    Error message:
        "42000/ -Nested aggregate and window functions are not allowed".
    This behaviour *MEETS* requirements of SQL standard, see "SQL:2011 Foundation,
    Subclause 6.9 <set function specification>, Syntax Rule 1 (PDF page 238)":
        "If <aggregate function> specifies a <general set function>,
        then the <value expression> simply contained in the <general set function>
        shall not contain a <set function specification> or a <query expression>."
    Checked on 4.0.8.3352-d9835fd; 3.0.15.33893-e57e23e
"""

import pytest
from firebird.qa import *

db = db_factory()
substitutions = [('[ \t]+', ' ')]
act = python_act('db', substitutions = substitutions)

@pytest.mark.version('>=3.0,<5')
def test_1(act: Action):

    test_script = """
        set list on;
        select
            sum(
                sum(
                    (select sum(rf.rdb$field_position) from rdb$relation_fields rf)
                   )
               )
        from
            rdb$database
        ;
    """

    expected_stdout = """
        SUM <null>
    """

    act.expected_stdout = expected_stdout
    act.isql(input = test_script, combine_output = True)
    assert act.clean_stdout == act.clean_expected_stdout
