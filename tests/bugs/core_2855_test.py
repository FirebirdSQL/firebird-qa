#coding:utf-8

"""
ID:          issue-3240
ISSUE:       https://github.com/FirebirdSQL/firebird/issues/3240
TITLE:       Error when computed fields have others computed fields dependencies (CORE-2855)
DESCRIPTION:
    The report's table: six computed columns, each a simple CASE with ten WHENs on the column before it.
    Up to 2.5 the operand of a simple CASE was compiled once per WHEN, so the chain grew about ten times
    per level and CREATE TABLE failed with "request size limit exceeded". Now the table must be created,
    and a row on a WHEN branch (3) and one on the ELSE branch (42) must come through all six levels.
NOTES:
    [07.12.2026] andrevanzuydam
        Only the simple CASE form from the report is covered. The same chain written as a searched CASE
        ("case when value_calc1 = 1 then 1 ...") still hits the request size limit on 6.0; dimitr called
        that cost a misuse of computed fields rather than a bug.
        Fixed by bf77761d84 ("Refactored COALESCE, DECODE and (simple) CASE, using new BLR verbs"), first
        released in 3.0.0: blr_decode evaluates the CASE operand once.
        Confirmed bug on 2.5.9.27139: CREATE TABLE fails with "request size limit exceeded".
        Checked on 3.0.8 (embedded isql) and 6.0.0.2550.
    [28.12.2026] pzotov
        Checked on 6.0.0.2626-1e3faa8; 5.0.5.2084-e26b265; 4.0.8.3400-572294c; 3.0.15.33940-33ddb0c
"""

import pytest
from firebird.qa import *

db = db_factory()

test_script = """
    set bail on;
    create table temp_table (
            id integer not null,
            value1 integer,
            value_calc1 computed by (
                case value1
                when 1 then 1
                when 2 then 2
                when 3 then 3
                when 4 then 4
                when 5 then 5
                when 6 then 6
                when 7 then 7
                when 8 then 8
                when 9 then 9
                when 10 then 10
                else 11
                end
            ),
            value_calc2 computed by (
                case value_calc1
                when 1 then 1
                when 2 then 2
                when 3 then 3
                when 4 then 4
                when 5 then 5
                when 6 then 6
                when 7 then 7
                when 8 then 8
                when 9 then 9
                when 10 then 10
                else 11
                end
            ),
            value_calc3 computed by (
                case value_calc2
                when 1 then 1
                when 2 then 2
                when 3 then 3
                when 4 then 4
                when 5 then 5
                when 6 then 6
                when 7 then 7
                when 8 then 8
                when 9 then 9
                when 10 then 10
                else 11
                end
            ),
            value_calc4 computed by (
                case value_calc3
                when 1 then 1
                when 2 then 2
                when 3 then 3
                when 4 then 4
                when 5 then 5
                when 6 then 6
                when 7 then 7
                when 8 then 8
                when 9 then 9
                when 10 then 10
                else 11
                end
            ),
            value_calc5 computed by (
                case value_calc4
                when 1 then 1
                when 2 then 2
                when 3 then 3
                when 4 then 4
                when 5 then 5
                when 6 then 6
                when 7 then 7
                when 8 then 8
                when 9 then 9
                when 10 then 10
                else 11
                end
            ),
            value_calc6 computed by (
                case value_calc5
                when 1 then 1
                when 2 then 2
                when 3 then 3
                when 4 then 4
                when 5 then 5
                when 6 then 6
                when 7 then 7
                when 8 then 8
                when 9 then 9
                when 10 then 10
                else 11
                end
            )
    );
    commit;
    set bail off;
    insert into temp_table(id, value1) values (1, 3);
    insert into temp_table(id, value1) values (2, 42);
    commit;
    set list on;
    select id, value_calc1, value_calc6 from temp_table order by id;
"""

act = isql_act('db', test_script)

expected_stdout = """
    ID                              1
    VALUE_CALC1                     3
    VALUE_CALC6                     3
    ID                              2
    VALUE_CALC1                     11
    VALUE_CALC6                     11
"""

@pytest.mark.version('>=3.0')
def test_1(act: Action):
    act.expected_stdout = expected_stdout
    act.execute(combine_output = True)
    assert act.clean_stdout == act.clean_expected_stdout
