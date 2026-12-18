#coding:utf-8

"""
ID:          issue-NNNN
ISSUE:       https://github.com/FirebirdSQL/firebird/issues/NNNN
TITLE:       A prepared ALTER TABLE that failed once says the table doesn't exist on every later execution
DESCRIPTION:
    A DDL statement keeps the relation it saved during an execution, and a flag saying it was saved,
    in its compiler scratch. When ALTER TABLE fails, the relation is cleared but the flag stays, so
    the next execution of the same prepared statement finds no relation: "Table ... does not exist"
    (or "Table unknown" before 6.0), even after the cause of the failure is gone. A prepared
    CREATE OR ALTER VIEW, run three times, fails the third time for the same reason.
    Test prepares each statement once and executes it several times, one transaction each, and
    prints "ok" or whether the error is the same as the first execution's.
NOTES:
    Confirmed bug on 6.0.0.SNAPSHOT_BUILD-b84db08316 (a debug build crashes on the second execution
    of the failed ALTER TABLE), 5.0.4 and 3.0.14.
"""

import pytest
from firebird.qa import *
from firebird.driver import DatabaseError

db = db_factory()
act = python_act('db')


def run_prepared(con, sql, before = None, times = 3):
    cur = con.cursor()
    ps = cur.prepare(sql)
    first = None
    for i in range(times):
        for s in (before or {}).get(i, []):
            con.execute_immediate(s)
            con.commit()
        try:
            cur.execute(ps)
            con.commit()
            print(f'run {i}: ok')
        except DatabaseError as e:
            con.rollback()
            if first is None:
                first = str(e)
                print(f'run {i}: error')
            else:
                print(f'run {i}: ' + ('same error' if str(e) == first else 'other error: ' + str(e)))
    ps.free()


@pytest.mark.version('>=3.0')
def test_1(act: Action, capsys):
    with act.db.connect() as con:
        con.execute_immediate('create table t1 (a int, b varchar(1))')
        con.execute_immediate('create table t2 (a int, b varchar(1), c int)')
        con.execute_immediate('create table t3 (a int)')
        con.commit()

        print('failing ALTER TABLE')
        run_prepared(con, "alter table t1 alter b set default 'x', alter b to a")

        print('ALTER TABLE that fails, then succeeds once the clash is gone')
        run_prepared(con, 'alter table t2 alter b to c', before = {1: ['alter table t2 drop c']}, times = 2)

        print('CREATE OR ALTER VIEW')
        run_prepared(con, 'create or alter view v3 as select a from t3')

    act.expected_stdout = """
        failing ALTER TABLE
        run 0: error
        run 1: same error
        run 2: same error
        ALTER TABLE that fails, then succeeds once the clash is gone
        run 0: error
        run 1: ok
        CREATE OR ALTER VIEW
        run 0: ok
        run 1: ok
        run 2: ok
    """
    act.stdout = capsys.readouterr().out
    assert act.clean_stdout == act.clean_expected_stdout
