#coding:utf-8

"""
ID:          functional.dtt.test_3fa72696
ISSUE:       https://github.com/FirebirdSQL/firebird/issues/9317
TITLE:       Declared local temporary table keeps its rows after the PSQL frame ends
DESCRIPTION:
    Test creates selectable procedure that declares local temporary table (DLTT),
    inserts two rows into it and returns their count. Then this procedure is
    called TWICE within the same connection.

    Each invocation of the PSQL frame must start with EMPTY content of the declared
    local temporary table, so BOTH calls must return rows_seen = 2.

    Before the fix the second call returned 4: rows of the previous invocation
    remained in the table (and remained visible because Request::getLocalTableInstanceId()
    returns the same temp-instance id for the same request object).
    Root cause (see src/dsql/StmtNodes.cpp, DeclareLocalTableNode::reset()):
    permanent->deletePages() was invoked WITHOUT setting tdbb->tdbb_temp_frame_id
    to the id of the frame being reset, so getTempPages() resolved pages of some
    other ("wrong") frame and nothing was actually deleted.

TEST_PLAN:
    1. Create procedure sp_ltt_rows (see script in the test body).
    2. Execute 'select p.rows_seen from sp_ltt_rows p' twice using the SAME
       prepared statement (this guarantees that the same request is reused).
    3. Check that output contains rows_seen = 2 exactly twice.

NOTES:
    FB commit (2026-11-19):
        https://github.com/FirebirdSQL/firebird/commit/91b7b9583398c78f0d01e57ed149b3d7405a0c82
        "Fix #9317: Declared local temporary table keeps its rows after the PSQL frame ends"

    [05.12.2026] pzotov
    Confirmed difference on:
        * 6.0.0.2488-6158583 (bug reproduced: 1st call returns 2, 2nd call returns 4).
        * 6.0.0.2496-f0accd6 (fix present: both calls return 2)
    Checked on 6.0.0.2542-5d98ffc.
"""

import pytest
from firebird.qa import *

db = db_factory()

substitutions = [('[ \t]+', ' '), (r'\n\s*\n+', '\n')]
act = python_act('db', substitutions = substitutions)

test_script = """
    set bail on;
    set list on;
    set autoterm on;
    commit;
    create or alter procedure sp_ltt_rows returns(rows_seen int) as
        declare temporary table ltt_rows(id int);
    begin
        insert into ltt_rows(id) values(1);
        insert into ltt_rows(id) values(2);
        select count(*) from ltt_rows into rows_seen;
        suspend;
    end;
"""

#-----------------------------------------------------------

@pytest.mark.version('>=6.0')
def test_1(act: Action, capsys):

    act.isql(switches=['-q'], input = test_script, combine_output = True)
    assert act.return_code == 0, act.stdout
    act.reset()

    with act.db.connect() as con:
        cur = con.cursor()
        ps = cur.prepare('select p.rows_seen from sp_ltt_rows p')
        for call_no in (1, 2):
            # the same prepared statement is used for both calls, thus the same
            # request (and the same DLTT temp-instance id) is reused:
            rs = cur.execute(ps)
            for row in rs:
                print(f'call #{call_no}: rows_seen={row[0]}')
            rs.close() # <<< EXPLICITLY CLOSING CURSOR RESULTS, see notes in functional/dtt/test_dtt_indices_01.py
        ps.free()

    act.expected_stdout = """
        call #1: rows_seen=2
        call #2: rows_seen=2
    """
    act.stdout = capsys.readouterr().out
    assert act.clean_stdout == act.clean_expected_stdout
