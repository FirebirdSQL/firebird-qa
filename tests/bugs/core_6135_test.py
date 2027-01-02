#coding:utf-8

"""
ID:          issue-6384
ISSUE:       https://github.com/FirebirdSQL/firebird/issues/6384
JIRA:        CORE-6135
TITLE:       An error occurred while trying to change the service (non-user) domain if there are interrelated views
DESCRIPTION:
    SOME$VIEW1 selects SOME$TABLE.SOME$FIELD and SOME$VIEW2 selects SOME$VIEW1, so both view columns take the
    table column's implicit domain RDB$.. as their source. ALTER TABLE ... ALTER COLUMN ... TYPE <domain>
    erased that domain but moved only SOME$VIEW1 to the new one, and the commit failed with "cannot delete
    DOMAIN RDB$.., there are 1 dependencies".
    Test runs the reporter's script with a BIGINT domain, so the column's type changes, then checks both
    views use the new domain, a value wider than INTEGER reads through SOME$VIEW2 and no implicit domain is
    left unused. A procedure and a function reading SOME$TABLE, run before the change, must still run after
    it in the same attachment (an early fix left them failing with "Statement format outdated").
NOTES:
    Confirmed problem on 6.0.0.2550-427c899.
    Checked on 6.0.0.2550-427c899 with the fix (26c58918).
    Same cause as issues 3440 (CORE-3060) and 5140 (CORE-4844).
"""

import pytest
from firebird.qa import *

db = db_factory()

test_script = """
    set list on;
    create table some$table (some$field integer);
    create view some$view1 (some$field) as select t.some$field from some$table t;
    create view some$view2 (some$field) as select t.some$field from some$view1 t;
    commit;

    set term ^;
    create procedure some$proc returns (o bigint) as
    begin
        for select some$field from some$table into :o do suspend;
    end^
    create function some$func returns bigint as
        declare r bigint;
    begin
        select max(some$field) from some$table into :r;
        return r;
    end^
    set term ;^
    commit;

    select count(*) as proc_rows_before from some$proc;
    select some$func() as func_before from rdb$database;

    create domain d$some$domain as bigint;
    commit;
    alter table some$table alter column some$field type d$some$domain;
    commit;

    select trim(rdb$relation_name) as relation_name, trim(rdb$field_source) as field_source
    from rdb$relation_fields where rdb$field_name = 'SOME$FIELD' order by 1;

    insert into some$table values (9000000000);
    select some$field as via_view2 from some$view2;
    select o as via_proc from some$proc;
    select some$func() as via_func from rdb$database;

    select count(*) as unused_implicit_domains from rdb$fields f
    where f.rdb$field_name starting with 'RDB$' and f.rdb$system_flag = 0
      and not exists (select 1 from rdb$relation_fields x where x.rdb$field_source = f.rdb$field_name)
      and not exists (select 1 from rdb$procedure_parameters x where x.rdb$field_source = f.rdb$field_name)
      and not exists (select 1 from rdb$function_arguments x where x.rdb$field_source = f.rdb$field_name);
"""

act = isql_act('db', test_script, substitutions = [('[ \t]+', ' ')])

expected_stdout = """
    PROC_ROWS_BEFORE 0
    FUNC_BEFORE <null>
    RELATION_NAME SOME$TABLE
    FIELD_SOURCE D$SOME$DOMAIN
    RELATION_NAME SOME$VIEW1
    FIELD_SOURCE D$SOME$DOMAIN
    RELATION_NAME SOME$VIEW2
    FIELD_SOURCE D$SOME$DOMAIN
    VIA_VIEW2 9000000000
    VIA_PROC 9000000000
    VIA_FUNC 9000000000
    UNUSED_IMPLICIT_DOMAINS 0
"""

@pytest.mark.version('>=6.0')
def test_1(act: Action):
    act.expected_stdout = expected_stdout
    act.execute(combine_output = True)
    assert act.clean_stdout == act.clean_expected_stdout
