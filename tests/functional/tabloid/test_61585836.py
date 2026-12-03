#coding:utf-8

"""
ID:          functional.tabloid.test_61585836
ISSUE:       https://github.com/FirebirdSQL/firebird/commit/615858368f17b400d43e2a5c0eddda5516f25dc0
TITLE:       Postfix for #9296: fixed a memory leak regression
DESCRIPTION:
    Initial fix: commit 3dc55fb5dd (16.11.2026) - replaced the "pthread_mutex_lock failed" error with correct
    'Statement format outdated, need to be reprepared'.
    Postfix: commit 615858368f (18.11.2026, src/jrd/req.h) - "fixed a memory leak regression".

    The initial fix introduced a memory leak: when a PREPARED DML statement is executed many times INSIDE a
    transaction that has executed DDL (so the underlying relation obtained a new format), every execution leaks
    the record buffers that setResources() allocates for the request (about 300-400 bytes per execution).
    ::: NB ::: LEAK GROWED WITH RECORD SIZE, thus test uses 'wide' table. Run without DDL does not leak.
    TEST_PLAN:
    1. Create table TEST (id int, val varchar(<WIDE_COLUMN_LEN>));
    2. Prepare a cursor with INSERT INTO TEST (id, val) VALUES (?, ?) and execute it once.
    3. In the SAME transaction execute DDL: ALTER TABLE TEST ADD COLUMN <new>;
       (this makes the statement's relation change its format).
    4. Execute the same prepared INSERT <N_EXEC> times in the same transaction, measuring PRIVATE memory of the server
       process that serves our attachment (we obtain it using psutil.Process(<mon$server_pid>).
    5. Control batch runs the same loop but WITHOUT any DDL in the transaction.
       Expected: memory growth in the DDL batch must be small (< 10 MB), and approx. equal to the control batch growth.
NOTES:
    [03.12.2026] pzotov
    Test was implemented using AI (ZCode) 19.11.2026 and then refactored.
    Confirmed difference on:
        * 6.0.0.2483-8ecd851 -- FAILED: DDL batch grew private memory by ~3.3 MB per 50 executions (control batch: ~0 MB);
        * 6.0.0.2488-6158583 -- passed: DDL batch grew private memory by ~0.25 MB, same as control.
    Both SS and CS have been checked.
"""

import random
import string
import psutil
import pytest
from firebird.qa import *
from firebird.driver import tpb, Isolation

##########################
###   S E T T I N G S  ###
##########################
N_EXEC = 50
WIDE_COLUMN_LEN = 32600
MAX_ALLOWED_GROWTH_MB = 0.5
#########################

db = db_factory(init = f'create table test (id int, val varchar({WIDE_COLUMN_LEN}));')
act = python_act('db')

@pytest.mark.version('>=6.0')
@pytest.mark.ai
def run_batch(act: Action, with_ddl, batch_no):
    # ONE transaction: optional DDL that changes the format of TEST, then
    # many executions of the same prepared statement, commit.
    # NOTE: first execution of the statement is done AFTER the DDL:
    # since fix 3dc55fb a statement that was prepared BEFORE the DDL
    # raises 'Statement format outdated, need to be reprepared' on execution.
    with act.db.connect() as con:
        con.begin(tpb(Isolation.SNAPSHOT))
        cur = con.cursor()
    
        cur.execute('select mon$server_pid from mon$attachments where mon$attachment_id = current_connection')
        srv_process = psutil.Process(cur.fetchone()[0])

        if with_ddl:
            ddl_cur = con.cursor()
            ddl_cur.execute(f'alter table test add col_ddl_{batch_no} int')
            ddl_cur.close()
        cur.execute('insert into test (id, val) values (?, ?)', (0, 'warmup'))  # prepare + first execution

        mem_ini = srv_process.memory_info().private / 1048576.0

        for i in range(1, N_EXEC + 1):
            length = WIDE_COLUMN_LEN
            characters = string.ascii_letters + string.digits
            random_string = ''.join(random.choices(characters, k=length))
            #ins_cur.execute('insert into test (id, val) values (?, ?)', (i, 'x' * 50))
            cur.execute('insert into test (id, val) values (?, ?)', (i, random_string))
        growth = srv_process.memory_info().private / 1048576.0 - mem_ini
        con.commit()

    print(f'batch {"WITH ddl" if with_ddl else "no ddl "}: memory growth = {growth:.2f} MB')
    return growth

#-------------------------------------------------------

def test_1(act: Action):

    # control batch: same amount of executions, no DDL inside the transaction
    growth_no_ddl = run_batch(act, with_ddl = False, batch_no = 0)

    # measured batch: DDL inside the transaction changes format of TEST
    growth_with_ddl = run_batch(act, with_ddl = True, batch_no = 1)

    print(f'growth no_ddl={growth_no_ddl:.2f} MB, with_ddl={growth_with_ddl:.2f} MB')
    assert growth_with_ddl < MAX_ALLOWED_GROWTH_MB, \
        f'memory leak: DDL batch grew server memory by {growth_with_ddl:.2f} MB ' \
        f'(control batch: {growth_no_ddl:.2f} MB, {N_EXEC} executions)'
