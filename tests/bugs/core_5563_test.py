#coding:utf-8

"""
ID:          issue-5830
ISSUE:       5830
TITLE:       Use exception instead bugcheck for EVL_expr
DESCRIPTION:
    The test runs a query with a nested aggregate: one sum() call stands inside another sum() call. The SQL standard forbids such
    a query (see NOTES). The query runs inside an execute block, and the test prints the caught gdscode and sqlstate.
NOTES:
    [19.06.2018] pzotov
    Ability to use nested aggregate looks strange.
    Query like here can not be run in MS SQL or Postgress.
    Sent letters to dimitr, 19.06.2018.

    [20.12.2026] pzotov
    Expected output for this test must be ERROR "Nested aggregate and window functions are not allowed".
    This behaviour _MEETS_ requirements of SQL standard, see
       "SQL:2011 Foundation, Subclause 6.9 <set function specification>, Syntax Rule 1 (PDF page 238)":
        "If <aggregate function> specifies a <general set function>,
        then the <value expression> simply contained in the <general set function>
        shall not contain a <set function specification> or a <query expression>"
    Following commit have changed old behaviour (when this test output was `SUM <NULL>`):
        3x: 8a93794956914c8d5771ae68e5d54a4a1c435c26
        4x: 09fad7a3d279cecb959e8980224bd4ec526fb743
        5x: 361e0024d93e34b5fe92c396a3ea3d2d28234a82
        6x: 61cce64a4ae7a1c3abaf3928093bbd2221a94040
        // message: Attempt to fix #8012: SELECT crashes the server

    It is enough to check only presense of appropriate gdscode and sqlstate when trying to run such code.
    Check for error text not needed (moreover, it can be changed in the future).

    Checked on 6.0.0.2606; 5.0.5.2061; 4.0.8.3391; 3.0.15.33929.
"""

import pytest
from firebird.qa import *

db = db_factory()
substitutions = [('[ \t]+', ' ')]
act = python_act('db', substitutions = substitutions)

@pytest.mark.version('>=3.0')
def test_1(act: Action):

    test_script = """
        set list on;
        set term ^;
        execute block returns( o_normal_output int, o_gdscode int, o_sqlstate varchar(6)) as
        begin
            begin
                execute statement
                q'#
                    select
                        sum(
                            sum(
                                (select sum(rf.rdb$field_position) from rdb$relation_fields rf)
                               )
                           )
                    from
                        rdb$database
                #'
                into o_normal_output
                ;
            when any do
                begin
                    o_gdscode = gdscode;
                    o_sqlstate = sqlstate;
                end
            end
            suspend;
        end ^
        set term ;^
    """

    expected_stdout = """
        O_NORMAL_OUTPUT <null>
        O_GDSCODE 335544569
        O_SQLSTATE 42000
    """

    act.expected_stdout = expected_stdout
    act.isql(input = test_script, combine_output = True)
    assert act.clean_stdout == act.clean_expected_stdout
