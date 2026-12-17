#coding:utf-8

"""
ID:          issue-NNNN
ISSUE:       https://github.com/FirebirdSQL/firebird/issues/NNNN
TITLE:       ALTER TABLE that renames a column and changes its type in one statement crashes the server
DESCRIPTION:
    The second clause names the column by its new name. Since commit 11dec10f9f (the fix for #7924),
    DDL_resolve_intl_type() doesn't find that name among the relation's fields and dereferences a
    null type. Test renames a column and widens it in one statement, then stores a value that needs
    the new length.
NOTES:
    Confirmed crash (SIGSEGV) on 6.0.0.SNAPSHOT_BUILD-b84db08316; 3.0.14, 4.0.7 and 5.0.4 run it.
"""

import pytest
from firebird.qa import *

db = db_factory()

test_script = """
    set list on;
    create table test (id int, v varchar(1));
    commit;
    alter table test alter v to v2, alter v2 type varchar(2);
    commit;
    insert into test (id, v2) values (1, 'ab');
    select id, v2 from test;
"""

act = isql_act('db', test_script, substitutions = [('[ \t]+', ' ')])

expected_stdout = """
    ID 1
    V2 ab
"""

@pytest.mark.version('>=3.0')
def test_1(act: Action):
    act.expected_stdout = expected_stdout
    act.execute(combine_output = True)
    assert act.clean_stdout == act.clean_expected_stdout
