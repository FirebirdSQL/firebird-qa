#coding:utf-8
"""
ID:          issue-9474
ISSUE:       https://github.com/FirebirdSQL/firebird/pull/9474
TITLE:       A prepared ALTER TABLE that failed once says the table doesn't exist on every later execution
DESCRIPTION:
    A DDL statement keeps the relation it saved during an execution, and a flag saying it was saved, in its compiler scratch.
    When ALTER TABLE fails, the relation is cleared but the flag stays. The next execution of the same prepared statement then
    finds no relation: "Table ... does not exist" (or "Table unknown" before 6.0), even after the cause of the failure is gone.
    A prepared CREATE OR ALTER VIEW, run three times, fails the third time for the same reason. An EXECUTE STATEMENT in a PSQL
    loop, which reuses its prepared statement, never gets past the first failure. The test prepares each statement once and
    executes it several times, one transaction each. It prints "ok" or whether the error is the same as the first execution's.
    There is no issue for this bug: ID and ISSUE name the pull request with the fix.
NOTES:
    [30.12.2026] andrevanzuydam
    Generated with Claude Code
    Confirmed bug on 6.0.0.2575-b84db08316 (a debug build crashes on the second execution of the failed ALTER TABLE).
    The failing ALTER TABLE also fails this way on 5.0.4 and 3.0.14; the test is marked for 6.0, where the fix is.
    Checked on 6.0.0.2636-984b9b5.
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
    cur.close()
    ps.free()


@pytest.mark.ai
@pytest.mark.version('>=6.0')
def test_1(act: Action, capsys):
    with act.db.connect() as con:
        con.execute_immediate('create table t1 (a int, b varchar(1))')
        con.execute_immediate('create table t2 (a int, b varchar(1), c int)')
        con.execute_immediate('create table t3 (a int)')
        con.execute_immediate('create table t4 (a int, b varchar(1), c int)')
        con.commit()

        print('failing ALTER TABLE')
        run_prepared(con, "alter table t1 alter b set default 'x', alter b to a")

        print('ALTER TABLE that fails, then succeeds once the clash is gone')
        run_prepared(con, 'alter table t2 alter b to c', before = {1: ['alter table t2 drop c']}, times = 2)

        print('CREATE OR ALTER VIEW')
        run_prepared(con, 'create or alter view v3 as select a from t3')

        print('EXECUTE STATEMENT in a loop')
        con.execute_immediate("""
            execute block as
                declare i int = 0;
            begin
                while (i < 2) do
                begin
                    begin
                        execute statement 'alter table t4 alter b to c';
                        when any do begin end
                    end
                    if (i = 0) then
                        execute statement 'alter table t4 drop c';
                    i = i + 1;
                end
            end
        """)
        con.commit()
        cur = con.cursor()
        cur.execute("select trim(rdb$field_name) from rdb$relation_fields where rdb$relation_name = 'T4' order by 1")
        print(','.join(r[0] for r in cur.fetchall()))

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
        EXECUTE STATEMENT in a loop
        A,C
    """
    act.stdout = capsys.readouterr().out
    assert act.clean_stdout == act.clean_expected_stdout
