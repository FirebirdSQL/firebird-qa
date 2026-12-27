#coding:utf-8

"""
ID:          table.alter.format-after-failed-ddl
TITLE:       ALTER COLUMN TYPE keeps its new record format when a later DDL on the table fails
DESCRIPTION:
    With AUTODDL OFF, ALTER TABLE ... ALTER ... TYPE widens a column, then a DDL statement on the same
    table fails (here CREATE UNIQUE INDEX over duplicate values), then the transaction commits.
    The new record format must still be made: RDB$RELATIONS.RDB$FORMAT moves to 2 and the wider
    value can be stored, also from a new attachment.
    6.0 makes the new format when a statement first loads the table. When that statement is the DDL
    that fails, its savepoint undoes the new format, and the COMMIT then keeps the new column type
    in RDB$FIELDS with the old record format: RDB$FORMAT stays 1 and the wider value is refused.
NOTES:
    Confirmed on 6.0.0.2626-1e3faa8d16: RDB$FORMAT 1 and "string right truncation, expected length 10,
    actual 15". 5.0.4, 4.0.7 and 3.0.14 fail the COMMIT instead and roll the transaction back.
"""

import pytest
from firebird.qa import *

db = db_factory()

act = isql_act('db', substitutions = [('[ \t]+', ' ')])

expected_stdout = """
    Statement failed, SQLSTATE = 23000
    unsuccessful metadata update
    -CREATE INDEX "PUBLIC"."TEST_S" failed
    -attempt to store duplicate value (visible to active transactions) in unique index "PUBLIC"."TEST_S"
    -Problematic key value is ("S" = 'a')
    RDB$FORMAT 2
    ROWS_STORED 3
"""

@pytest.mark.version('>=6.0')
def test_1(act: Action):
    test_sql = f"""
        set autoddl off;
        create table test (id int, s varchar(10));
        commit;
        insert into test values (1, 'a');
        insert into test values (2, 'a');
        commit;
        alter table test alter s type varchar(20);
        create unique index test_s on test (s);
        commit;
        connect '{act.db.dsn}' user '{act.db.user}' password '{act.db.password}';
        set list on;
        select rdb$format from rdb$relations where rdb$relation_name = upper('test');
        insert into test values (3, '123456789012345');
        select count(*) as rows_stored from test;
    """
    act.expected_stdout = expected_stdout
    act.isql(switches = ['-q'], input = test_sql, combine_output = True)
    assert act.clean_stdout == act.clean_expected_stdout
