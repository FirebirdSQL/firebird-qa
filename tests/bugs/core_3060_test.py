#coding:utf-8

"""
ID:          issue-3440
ISSUE:       https://github.com/FirebirdSQL/firebird/issues/3440
JIRA:        CORE-3060
TITLE:       ALTER VIEW fails when updating two or more related views in one transaction
DESCRIPTION:
    TEST2_VIEW selects from TEST_VIEW, so its column takes TEST_VIEW's implicit domain as its source.
    Both views are altered to a placeholder and back, in one transaction each. Altering TEST_VIEW erased its
    implicit domain while TEST2_VIEW still used it, and the commit failed with "cannot delete DOMAIN RDB$..,
    there are 1 dependencies". Test runs the reporter's sequence and checks both views end up with their
    original definitions and dependencies.
NOTES:
    Confirmed problem on 3.0.14.33856, 4.0.7.3271, 5.0.4.1812 and 6.0.0.2550-427c899.
    Same cause as issues 5140 (CORE-4844) and 6384 (CORE-6135).
    Checked on 6.0.0.2550-427c899 with the fix (26c58918).
"""

import pytest
from firebird.qa import *

db = db_factory()

test_script = """
    set list on;
    set autoddl off;
    create table test_table (id integer);
    create view test_view(t) as select id from test_table;
    create view test2_view(t2) as select t from test_view;
    commit;

    alter view test2_view(t2) as select cast(null as integer) from rdb$database;
    alter view test_view(t) as select cast(null as integer) from rdb$database;
    commit;

    alter view test2_view(t2) as select t from test_view;
    alter view test_view(t) as select id from test_table;
    commit;

    set autoddl on;
    select trim(rdb$relation_name) as view_name, cast(rdb$view_source as varchar(100)) as view_source
    from rdb$relations where rdb$relation_name in ('TEST_VIEW', 'TEST2_VIEW') order by 1;

    select trim(rdb$dependent_name) as dependent, trim(rdb$depended_on_name) as depended_on, trim(rdb$field_name) as field_name
    from rdb$dependencies where rdb$dependent_name in ('TEST_VIEW', 'TEST2_VIEW') and rdb$field_name is not null
    order by 1, 2;
"""

act = isql_act('db', test_script, substitutions = [('[ \t]+', ' ')])

expected_stdout = """
    VIEW_NAME TEST2_VIEW
    VIEW_SOURCE select t from test_view
    VIEW_NAME TEST_VIEW
    VIEW_SOURCE select id from test_table
    DEPENDENT TEST2_VIEW
    DEPENDED_ON TEST_VIEW
    FIELD_NAME T
    DEPENDENT TEST_VIEW
    DEPENDED_ON TEST_TABLE
    FIELD_NAME ID
"""

@pytest.mark.version('>=6.0')
def test_1(act: Action):
    act.expected_stdout = expected_stdout
    act.execute(combine_output = True)
    assert act.clean_stdout == act.clean_expected_stdout
