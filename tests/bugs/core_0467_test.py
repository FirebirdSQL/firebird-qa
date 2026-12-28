#coding:utf-8

"""
ID:          issue-813
ISSUE:       https://github.com/FirebirdSQL/firebird/issues/813
TITLE:       Increasing domain varchar size causes 335544321 on inserting
DESCRIPTION:
    One connection widens a VARCHAR domain from 2 to 3 characters with ALTER DOMAIN, then inserts a
    3-character value into a table column based on that domain and selects it back, without reconnecting.
    The DSQL metadata cache kept the column at its old length, so the insert or the select failed
    with "string right truncation, expected length 2, actual 3". All three rows must come back now.
JIRA:        CORE-467
NOTES:
    The reporter's script, verbatim, in one isql session (isql commits each DDL by default; per the
    issue comments, explicit commits don't change the result - only a new connection does).
    Confirmed bug on 5.0.4.1812: "string right truncation, expected length 2, actual 3" at the insert
    of 'abc'.
    Fixed by cbc687dbe7 ("Merge branch 'metacache'", 6.0): the DSQL relation cache is now per transaction
    and dropped when the metadata version moves. Not backported to 5.x.
    Checked on 6.0.0.2550-427c899009.
"""

import pytest
from firebird.qa import *

db = db_factory()

test_script = """
    set list on;
    create domain dom_test varchar(2);
    create table tbl_test(
      f1 smallint not null,
      f2 dom_test
    );

    insert into tbl_test values('1', 'ab');
    select * from tbl_test; /* this works of course */

    alter domain dom_test type varchar(3);

    insert into tbl_test values('2', 'ab');
    select * from tbl_test; /* still works */

    insert into tbl_test values('3', 'abc'); /* doesn't raise any exception */

    select * from tbl_test; /* but this returns 335544321 (arithmetic exception, numeric overflow, or string truncation) */
"""

act = isql_act('db', test_script, substitutions = [('[ \t]+', ' ')])

expected_stdout = """
    F1 1
    F2 ab
    F1 1
    F2 ab
    F1 2
    F2 ab
    F1 1
    F2 ab
    F1 2
    F2 ab
    F1 3
    F2 abc
"""

@pytest.mark.version('>=6.0')
def test_1(act: Action):
    act.expected_stdout = expected_stdout
    act.execute(combine_output = True)
    assert act.clean_stdout == act.clean_expected_stdout
