#coding:utf-8
"""
ID:          issue-7496
ISSUE:       https://github.com/FirebirdSQL/firebird/issues/7496
TITLE:       Cancel a GROUP BY over TCP while the first fetch is queued
DESCRIPTION:
    GROUP BY sorts the procedure output during cursor open. A second connection
    holds a row lock and checks a sequence to detect when the sort reads its input.
    The client must be able to cancel the blocked call even with a pending fetch.
    Release the lock and execute the same prepared statement again.
NOTES:
    A deferred execute leaves op_fetch or op_fetch_scroll in the receive queue.
    On an affected server the cancel waits behind the fetch until the lock times out.
    The timeout only bounds the wait. The sequence determines when to cancel.
    The test uses Connection._att because firebird-driver 2.1.2 has no public
    cancel_operation method on Connection.
    Reproduced on WI-T6.0.0.2642 (7e7394a056). Checked with the fix (7b16151467).
    Generated with AI assistance.
"""

from concurrent.futures import ThreadPoolExecutor
from time import monotonic, sleep

import pytest
from firebird.driver import DatabaseError, Isolation, tpb
from firebird.qa import Action, db_factory, python_act

FB_CANCEL_RAISE = 3
ISC_CANCELLED = 335544794

db = db_factory(init="""
    create sequence started;
    create table gate (id integer);
    insert into gate values (1);
    set term ^;
    create procedure input_rows returns (n integer)
    as
    begin
        n = next value for started;
        update gate set id = 2;
        n = 1;
        suspend;
        suspend;
    end^
    set term ;^
""")
act = python_act('db')


@pytest.mark.ai
@pytest.mark.version('>=6.0')
@pytest.mark.parametrize('scroll', [False, True], ids=['fetch', 'fetch_scroll'])
def test_1(act: Action, scroll):
    with act.db.connect() as con, act.db.connect() as control:
        cur = con.cursor()
        cur.execute('select mon$remote_protocol from mon$attachments '
                    'where mon$attachment_id = current_connection')
        if not (cur.fetchone()[0] or '').startswith('TCP'):
            pytest.skip('Requires a TCP connection')

        con.commit()
        con.begin(tpb(Isolation.READ_COMMITTED, lock_timeout=5))
        other = control.cursor()
        other.execute('update gate set id = 0')

        # Prepare the probe before the worker starts waiting for the row lock.
        check = 'select gen_id(started, 0) from rdb$database'
        assert other.execute(check).fetchone() == (0,)

        with cur.prepare('select n, count(*) from input_rows group by n') as stmt:
            def read():
                if scroll:
                    cur.open(stmt)
                    return cur.fetch_last()
                cur.execute(stmt)
                return cur.fetchone()

            with ThreadPoolExecutor(max_workers=1) as pool:
                result = pool.submit(read)
                try:
                    deadline = monotonic() + 10
                    while other.execute(check).fetchone() == (0,):
                        if result.done():
                            pytest.fail(f'Query returned too early: {result.result()}')
                        if monotonic() >= deadline:
                            pytest.fail('The sort did not start')
                        sleep(0.01)

                    con._att.cancel_operation(FB_CANCEL_RAISE)
                    with pytest.raises(DatabaseError) as err:
                        result.result(timeout=10)
                    assert ISC_CANCELLED in err.value.gds_codes, str(err.value)
                    assert err.value.sqlstate == 'HY008'
                finally:
                    control.rollback()

            cur.close()
            try:
                assert read() == (1, 2)
            finally:
                cur.close()
