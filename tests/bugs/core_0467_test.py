#coding:utf-8

"""
ID:          issue-813
ISSUE:       https://github.com/FirebirdSQL/firebird/issues/813
TITLE:       Increasing domain varchar size causes 335544321 on inserting (CORE-467)
DESCRIPTION:
    Within same connection we:
        * alter VARCHAR domain from 2 to 3 characters;
        * insert 3-character value into a table column based on that domain;
        * select data from this table.
    All three rows must come back now, without error.
NOTES:
    [07.12.2026] andrevanzuydam
        The reporter's script, verbatim, in one isql session (isql commits each DDL by default; per the
        issue comments, explicit commits don't change the result - only a new connection does).
        Confirmed bug on 5.0.4.1812: "string right truncation, expected length 2, actual 3" at the insert
        of 'abc'.
        Fixed by cbc687dbe7 ("Merge branch 'metacache'", 6.0): the DSQL relation cache is now per transaction
        and dropped when the metadata version moves. Not backported to 5.x.
        Checked on 6.0.0.2550-427c899009.
    [28.12.2026] pzotov
        NOTE-1. Test script did NOT use `SET AUTODDL OFF` nor it call ISQL with command switch `-n`
        (both options that prevent COMMIT after each DDL). Thus it could not test metacache in 6x. FIXED.
        NOTE-2. The order of returning rows is unpredictable. We always have to add `order by ...` in the query
        that produces checked result.
        Checked on 6.0.0.2626-1e3faa8.
"""

import pytest
from firebird.qa import *

init_script = """
    create domain dom_test varchar(2) character set ascii;
    create table tbl_test(
      f1 smallint not null,
      f2 dom_test
    );
    commit;
"""
db = db_factory(init = init_script)

test_script = """
    set bail on;
    set list on;
    SET AUTODDL OFF; -- [ ! ]
    commit;

    insert into tbl_test values('1', 'ab');
    alter domain dom_test type varchar(3); -- character set utf8;

    insert into tbl_test values('2', 'ab');

    set bail off;
    insert into tbl_test values('3', 'qwe'); -- must not raise error in 6x
    select * from tbl_test order by f1; -- must return all rows.
"""

act = isql_act('db', test_script, substitutions = [('[ \t]+', ' ')])

expected_stdout = """
    F1 1
    F2 ab
    F1 2
    F2 ab
    F1 3
    F2 qwe
"""

@pytest.mark.version('>=6.0')
def test_1(act: Action):
    act.expected_stdout = expected_stdout
    act.execute(charset = 'utf8', combine_output = True)
    assert act.clean_stdout == act.clean_expected_stdout
