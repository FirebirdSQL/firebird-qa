#coding:utf-8

"""
ID:          issue-4852
ISSUE:       https://github.com/FirebirdSQL/firebird/issues/4852
TITLE:       Invalid DB_KEY based retrievals when concatenation is involved
DESCRIPTION:
    A condition on a concatenation that holds RDB$DB_KEY must not be looked up by DB_KEY:
    the concatenated value isn't this table's DB_KEY. Test shows the plans of the issue's
    statements, then counts the rows such conditions find: each must find the row it names.
JIRA:        CORE-4534
NOTES:
    Confirmed bug on 6.0.0.SNAPSHOT_BUILD-b84db08316: the plans use INDEX () and the counts below
    are 0 instead of 1.
    Checked on 6.0.0.SNAPSHOT_BUILD with the fix.
"""

import pytest
from firebird.qa import *

db = db_factory()

test_script = """
    set list on;
    create table k (id int);
    create table k2 (id int);
    commit;
    insert into k values (1); insert into k values (2);
    insert into k2 values (1); insert into k2 values (2);
    commit;

    set planonly;
    select * from rdb$database where rdb$db_key = x'0000000000000000';
    select * from rdb$database where rdb$db_key || '' = x'0000000000000000';
    select * from rdb$database where rdb$db_key || x'FFFFFFFFFFFFFFFF' = x'0000000000000000';
    select * from rdb$database where rdb$db_key || rdb$db_key = x'0000000000000000';
    set planonly off;
    set plan off;

    select count(*) literal_after from k
     where rdb$db_key || x'FFFFFFFFFFFFFFFF' = (select rdb$db_key from k where id = 1) || x'FFFFFFFFFFFFFFFF';
    select count(*) literal_before from k
     where x'FFFFFFFFFFFFFFFF' || rdb$db_key = x'FFFFFFFFFFFFFFFF' || (select rdb$db_key from k where id = 1);
    select count(*) same_key_twice from k
     where rdb$db_key || rdb$db_key = (select rdb$db_key from k where id = 1) || (select rdb$db_key from k where id = 1);
    select count(*) two_tables from k join k2 on k2.id = k.id
     where k.rdb$db_key || k2.rdb$db_key = (select rdb$db_key from k where id = 1) || (select rdb$db_key from k2 where id = 1);
    select count(*) plain from k where rdb$db_key = (select rdb$db_key from k where id = 1);
"""

substitutions = [('[ \t]+', ' ')]

act = isql_act('db', test_script, substitutions = substitutions)

expected_stdout = """
    PLAN ("SYSTEM"."RDB$DATABASE" INDEX ())
    PLAN ("SYSTEM"."RDB$DATABASE" NATURAL)
    PLAN ("SYSTEM"."RDB$DATABASE" NATURAL)
    PLAN ("SYSTEM"."RDB$DATABASE" NATURAL)
    LITERAL_AFTER 1
    LITERAL_BEFORE 1
    SAME_KEY_TWICE 1
    TWO_TABLES 1
    PLAIN 1
"""

@pytest.mark.version('>=6.0')
def test_1(act: Action):
    act.expected_stdout = expected_stdout
    act.execute(combine_output = True)
    assert act.clean_stdout == act.clean_expected_stdout
