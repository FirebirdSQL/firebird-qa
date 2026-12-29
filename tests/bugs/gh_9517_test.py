#coding:utf-8

"""
ID:          issue-9517
ISSUE:       https://github.com/FirebirdSQL/firebird/issues/9517
TITLE:       ALTER COLUMN TYPE keeps its new record format when a later DDL on the table fails
DESCRIPTION:
    With AUTODDL OFF, ALTER TABLE ... ALTER ... TYPE widens a column, then a DDL statement on the same
    table fails (here an ALTER TABLE that adds a column, a CHECK and a UNIQUE constraint over duplicate values), then the transaction commits.
    The new record format must still be made: RDB$RELATIONS.RDB$FORMAT moves to 2, a wider value
    stored in the same transaction can be read back from a new attachment, and the new attachment
    can store one too.
    6.0 makes the new format when a statement first loads the table. When that statement is the DDL
    that fails, its savepoint undoes the new format, and the COMMIT then keeps the new column type
    in RDB$FIELDS with the old record format: RDB$FORMAT stays 1 and the wider value is refused.
    The failed DDL only matters because its savepoint is undone: a plain SELECT that first loads the
    table under a savepoint which is then rolled back loses the new format the same way (second table,
    the case from the review of the fix).
    The test runs in two steps and reads the rows only once RDB$FORMAT is right: without the fix,
    reading them fails with "Format 3 missing", and after that the database shutdown at the last
    detach hangs, which would stop the whole run.
NOTES:
    Confirmed on 6.0.0.2626-1e3faa8d16: RDB$FORMAT 1, "string right truncation, expected length 10,
    actual 15" and "Format 3 missing for relation". 5.0.4, 4.0.7 and 3.0.14 fail the COMMIT instead and
    roll the transaction back.
    On 6.0.0.2626-1e3faa8d16 the first step fails and the test ends without a hang.
"""

import pytest
from firebird.qa import *

db = db_factory()

act = isql_act('db', substitutions = [('[ \t]+', ' ')])

expected_format = """
    Statement failed, SQLSTATE = 23000
    unsuccessful metadata update
    -ALTER TABLE "PUBLIC"."TEST" failed
    -violation of PRIMARY or UNIQUE KEY constraint "TEST_S" on table "PUBLIC"."TEST"
    -Problematic key value is ("S" = 'a')
    S a
    REL TEST
    RDB$FORMAT 2
    REL TEST2
    RDB$FORMAT 2
"""

expected_rows = """
    ID 1
    S a
    ID 2
    S a
    ID 3
    S 123456789012345
    ID 4
    S 123456789012345
    ID 1
    S a
    ID 2
    S 123456789012345
    ID 3
    S 123456789012345
"""

@pytest.mark.version('>=6.0')
def test_1(act: Action):
    # Step 1: the failed DDL, the COMMIT, and the record format seen from a new attachment.
    test_sql = f"""
        set autoddl off;
        set list on;
        create table test (id int, s varchar(10));
        create table test2 (id int, s varchar(10));
        commit;
        insert into test values (1, 'a');
        insert into test values (2, 'a');
        insert into test2 values (1, 'a');
        commit;
        alter table test alter s type varchar(20);
        alter table test add c int, add constraint test_c check (c > 0), add constraint test_s unique (s);
        insert into test (id, s) values (3, '123456789012345');
        alter table test2 alter s type varchar(20);
        savepoint spoint;
        select s from test2;
        rollback to spoint;
        release savepoint spoint;
        insert into test2 (id, s) values (2, '123456789012345');
        commit;
        connect '{act.db.dsn}' user '{act.db.user}' password '{act.db.password}';
        select trim(rdb$relation_name) as rel, rdb$format from rdb$relations
         where rdb$relation_name in (upper('test'), upper('test2')) order by 1;
    """
    act.expected_stdout = expected_format
    act.isql(switches = ['-q'], input = test_sql, combine_output = True)
    assert act.clean_stdout == act.clean_expected_stdout
    act.reset()

    # Step 2, only with the right format: a wider value stored and every row read back.
    test_sql = """
        set list on;
        insert into test (id, s) values (4, '123456789012345');
        select id, s from test order by id;
        insert into test2 (id, s) values (3, '123456789012345');
        select id, s from test2 order by id;
    """
    act.expected_stdout = expected_rows
    act.isql(switches = ['-q'], input = test_sql, combine_output = True)
    assert act.clean_stdout == act.clean_expected_stdout
