#coding:utf-8
"""
ID:          issue-9572
ISSUE:       https://github.com/FirebirdSQL/firebird/issues/9572
TITLE:       Cancel a statement over TCP after the client sends keepalive packets
DESCRIPTION:
    Run an EXECUTE BLOCK that waits for a row lock. Let the client send two
    op_dummy packets, then cancel the statement from another thread. Execute
    the same prepared statement again after the control connection releases the lock.
NOTES:
    The sequence confirms that execution has started. The lock timeout bounds
    the wait if the server queues op_cancel behind the keepalive packets.
    firebird-driver 2.1.2 exposes cancel_operation through Connection._att.
    Reproduced on WI-T6.0.0.2642 (7b16151467). Checked with the extension to
    https://github.com/FirebirdSQL/firebird/pull/9552 for issue #9572.
    Generated with AI assistance.
"""

from concurrent.futures import ThreadPoolExecutor
from time import monotonic, sleep

import pytest
from firebird.driver import DatabaseError, Isolation, connect, tpb
from firebird.qa import Action, db_factory, python_act

FB_CANCEL_RAISE = 3
ISC_CANCELLED = 335544794

db = db_factory(init="""
    create sequence started;
    create table gate (id integer);
    insert into gate values (1);
""")
act = python_act('db')


@pytest.mark.ai
@pytest.mark.version('>=6.0')
def test_1(act: Action, monkeypatch):
    with act.db.connect() as control:
        other = control.cursor()
        other.execute('select mon$remote_protocol from mon$attachments '
                      'where mon$attachment_id = current_connection')
        if not (other.fetchone()[0] or '').startswith('TCP'):
            pytest.skip('Requires a TCP connection')

        other.execute('update gate set id = 0')
        check = 'select gen_id(started, 0) from rdb$database'
        assert other.execute(check).fetchone() == (0,)

        # Use the same database configuration with keepalives on the worker connection.
        monkeypatch.setattr(act.db.get_config().config, 'value', 'DummyPacketInterval = 1')
        with connect(act.db.config_name) as con:
            con.begin(tpb(Isolation.READ_COMMITTED, lock_timeout=6))
            cur = con.cursor()
            sql = """
                execute block as
                begin
                    update gate set id = next value for started;
                end
            """
            with cur.prepare(sql) as stmt, ThreadPoolExecutor(max_workers=1) as pool:
                result = pool.submit(cur.execute, stmt)
                try:
                    deadline = monotonic() + 10
                    while other.execute(check).fetchone() == (0,):
                        if result.done():
                            pytest.fail(f'Statement returned too early: {result.result()}')
                        if monotonic() >= deadline:
                            pytest.fail('Statement did not start')
                        sleep(0.01)

                    # Allow two one-second keepalive intervals to elapse.
                    sleep(2.5)
                    con._att.cancel_operation(FB_CANCEL_RAISE)
                    with pytest.raises(DatabaseError) as err:
                        result.result(timeout=10)
                    assert ISC_CANCELLED in err.value.gds_codes, str(err.value)
                    assert err.value.sqlstate == 'HY008'
                finally:
                    control.rollback()

                cur.execute(stmt)
                assert cur.execute('select id from gate').fetchone() == (2,)
