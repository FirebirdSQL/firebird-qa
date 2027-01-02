#coding:utf-8

"""
ID:          issue-5140
ISSUE:       https://github.com/FirebirdSQL/firebird/issues/5140
JIRA:        CORE-4844
TITLE:       CREATE OR ALTER VIEW and column type (domain) bug
DESCRIPTION:
    VIEW_LEVEL1's column is an expression, so it gets an implicit domain RDB$..; VIEW_LEVEL2 selects from
    VIEW_LEVEL1 and takes the same RDB$.. as its column's source. CREATE OR ALTER VIEW_LEVEL1 as a plain
    column erased that domain while VIEW_LEVEL2 still used it, and the commit failed with "cannot delete
    DOMAIN RDB$.., there are 1 dependencies". A UNION column hit the same.
    Test alters the first view in both shapes and reads through the second one. Then it alters the second
    view as well and checks no implicit domain is left unused.
NOTES:
    Confirmed problem on 6.0.0.2550-427c899.
    Same cause as issues 3440 (CORE-3060) and 6384 (CORE-6135).
    Checked on 6.0.0.2550-427c899 with the fix (26c58918).
"""

import pytest
from firebird.qa import *

db = db_factory()

test_script = """
    set list on;
    create domain xint as integer;
    create table t (id xint);
    create view view_level1 (id) as select cast(null as xint) from rdb$database;
    create view view_level2 (id) as select id from view_level1;
    commit;
    insert into t values (7);
    commit;

    create or alter view view_level1 (id) as select id from t;
    commit;
    select id as level2_id from view_level2;
    select trim(rdb$field_source) as level1_source from rdb$relation_fields where rdb$relation_name = 'VIEW_LEVEL1';

    create or alter view view_level2 (id) as select cast(id + 1 as bigint) from t;
    commit;
    select id as level2_id from view_level2;

    create view a as select d.rdb$relation_id as val from rdb$database d union all select d.rdb$relation_id from rdb$database d;
    create view b as select val from a;
    commit;
    alter view a as select d.rdb$relation_id as val from rdb$database d;
    commit;
    select count(*) as b_rows from b;

    select count(*) as unused_implicit_domains from rdb$fields f
    where f.rdb$field_name starting with 'RDB$' and f.rdb$system_flag = 0
      and not exists (select 1 from rdb$relation_fields x where x.rdb$field_source = f.rdb$field_name)
      and not exists (select 1 from rdb$procedure_parameters x where x.rdb$field_source = f.rdb$field_name)
      and not exists (select 1 from rdb$function_arguments x where x.rdb$field_source = f.rdb$field_name);
"""

act = isql_act('db', test_script, substitutions = [('[ \t]+', ' ')])

expected_stdout = """
    LEVEL2_ID 7
    LEVEL1_SOURCE XINT
    LEVEL2_ID 8
    B_ROWS 1
    UNUSED_IMPLICIT_DOMAINS 0
"""

@pytest.mark.version('>=6.0')
def test_1(act: Action):
    act.expected_stdout = expected_stdout
    act.execute(combine_output = True)
    assert act.clean_stdout == act.clean_expected_stdout
