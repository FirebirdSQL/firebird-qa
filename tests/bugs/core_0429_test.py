#coding:utf-8

"""
ID:          issue-774
ISSUE:       https://github.com/FirebirdSQL/firebird/issues/774
TITLE:       ALTER TABLE: usage of DROP and ADD columns in a single statement (CORE-429).
DESCRIPTION:
    "ALTER TABLE T DROP COL1, ADD COL2 INT" could fail with "found dependencies" on a database just
    restored from a backup: restore started the system generators at zero, so the implicit domain made
    for COL2 could get the name the dropped COL1's domain had, and DFW then found COL1's dependency on it.
    The test backs up and restores a database with T(COL1), runs the report's statement on the restored
    database, and expects it to commit with COL2 on a domain whose name differs from COL1's old one.
NOTES:
    [07.12.2026] andrevanzuydam
        Precondition checked: after the restore COL1 is still on the domain it had before the backup.
        Fixed by 07c631f366 ("Fixed CORE-3461: DDL operations fail after backup/restore): restore sets RDB$FIELD_NAME
        and the other system generators from the highest existing RDB$n name. First released in 2.5.1.
        No build from before 2.5.1 was available, so the bug was not reproduced here.
        Checked on 2.5.9.27139 and on 6.0.0.2550 with this test.
    [28.12.2026] pzotov
        Checked on 6.0.0.2626-1e3faa8; 5.0.5.2084-e26b265; 4.0.8.3400-572294c; 3.0.15.33940-33ddb0c
"""

from pathlib import Path

import pytest
from firebird.qa import *

init_script = """
    create table t (col1 integer);
    create table old_source (src varchar(63));
    commit;
    insert into old_source select rdb$field_source from rdb$relation_fields
        where rdb$relation_name = 'T' and rdb$field_name = 'COL1';
    commit;
"""

db = db_factory(init = init_script)
act = python_act('db')
fbk_file = temp_file('tmp_core_429.fbk')

test_script = """
    set list on;
    select trim(rf.rdb$field_name) as col, iif(rf.rdb$field_source = o.src, 'SAME', 'CHANGED') as domain_after_restore
    from rdb$relation_fields rf cross join old_source o
    where rf.rdb$relation_name = 'T';

    alter table t drop col1, add col2 integer;
    commit;

    select trim(rf.rdb$field_name) as col, iif(rf.rdb$field_source = o.src, 'REUSED', 'NEW') as domain_after_alter
    from rdb$relation_fields rf cross join old_source o
    where rf.rdb$relation_name = 'T';

    insert into t (col2) values (2);
    select col2 from t;
"""

expected_stdout = """
    COL                             COL1
    DOMAIN_AFTER_RESTORE            SAME
    COL                             COL2
    DOMAIN_AFTER_ALTER              NEW
    COL2                            2
"""

@pytest.mark.version('>=3.0')
def test_1(act: Action, fbk_file: Path):
    act.gbak(switches = ['-b', act.db.dsn, str(fbk_file)])
    act.reset()
    act.gbak(switches = ['-rep', str(fbk_file), act.db.dsn])
    act.reset()
    act.expected_stdout = expected_stdout
    act.isql(switches = ['-q'], input = test_script, combine_output = True)
    assert act.clean_stdout == act.clean_expected_stdout
