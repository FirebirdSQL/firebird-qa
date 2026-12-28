#coding:utf-8

"""
ID:          issue-8793
ISSUE:       https://github.com/FirebirdSQL/firebird/pull/8793
TITLE:       Fix gbak output some errors and warnings to stderr instead of stdout
DESCRIPTION:
NOTES:
    [27.03.2026] pzotov
        Problem detected when make restore using FBSVCMGR: lost part of message that was in STDOUT before this fix.
        (see https://github.com/FirebirdSQL/firebird/pull/8793#issuecomment-4129482729).
        Confirmed problem on 6.0.0.1835
        Checked on 6.0.0.1843, 6.0.0.1858.
    [08.12.2026] andrevanzuydam
        Changed for #9420: CREATE INDEX no longer accepts an expression that depends on the session
        (RDB$GET_CONTEXT here), see https://github.com/FirebirdSQL/firebird/issues/9420.
        The index now takes its key from a table (scalar subquery) that is changed after the index is built,
        so restore still fails to build it, with the same messages.
    [28.12.2026] pzotov
        Replacement was suggested in https://github.com/FirebirdSQL/firebird-qa/pull/80 
        Prior version of this test was replaced: the problem shown in the issue #8793 has no link with PR#9420.
        Checked on 6.0.0.2626-1e3faa8
"""
import locale
import re
from pathlib import Path
import subprocess
import time
import pytest
from firebird.qa import *


init_script = """
    create table tmp(k int);
    insert into tmp(k) values(1);
    create table test(id int);
    insert into test select row_number()over() from rdb$types rows 10;
    commit;
    -- Keys are built while tmp.k = 1, so they are unique. Changing tmp.k does not touch the index,
    -- but restore builds it again with tmp.k = 0: every key becomes 0 and the unique index fails.
    create unique index test_x_unq on test computed by ( coalesce((select k from tmp), 0) * id );
    commit;
    update tmp set k = 0;
    commit;
"""
db = db_factory(init = init_script)

tmp_fbk = temp_file('gh_8793_tmp.fbk')
tmp_res = temp_file('gh_8793_tmp.res')
tmp_log = temp_file('gh_8793_tmp.log')
tmp_err = temp_file('gh_8793_tmp.err')


def strip_white(value):
    value = re.sub('(?m)^\\s+', '', value)
    return re.sub('(?m)\\s+$', '', value)

act = python_act('db')

@pytest.mark.version('>=6.0')
def test_1(act: Action, tmp_fbk: Path, tmp_res: Path, tmp_log: Path, tmp_err: Path, capsys):

    act.gbak(switches=['-b', act.db.dsn, str(tmp_fbk)])
    act.reset()

    
    for util_name in ('gbak','fbsvcmgr'):
        act.expected_stderr = 'MUST BE SOME NON-EMPTY TEXT! SEE QA-PLUGIN SOURCE!'
        if util_name == 'gbak':
            act.gbak(switches=['-rep', str(tmp_fbk), 'localhost:' + str(tmp_res)])
        else:
            act.svcmgr(switches=['action_restore', 'bkp_file', tmp_fbk, 'dbname', tmp_res, 'res_replace' ])

        for line in act.clean_stdout.splitlines():
            if (s := line.strip()):
                print(f'{util_name} STDOUT:' + s)

        for line in act.clean_stderr.splitlines():
            if (s := line.strip()):
                print(f'{util_name} STDERR:' + s)
        act.reset()

    expected_out = """
        gbak STDERR:gbak:cannot commit index "PUBLIC"."TEST_X_UNQ"
        gbak STDERR:gbak: ERROR:attempt to store duplicate value (visible to active transactions) in unique index "PUBLIC"."TEST_X_UNQ"
        gbak STDERR:gbak: ERROR:    Problematic key value is (<expression> = 0)
        gbak STDERR:gbak: ERROR:Database is not online due to failure to activate one or more indices.
        gbak STDERR:gbak: ERROR:    Run gfix -online to bring database online without active indices.

        fbsvcmgr STDOUT:gbak:cannot commit index "PUBLIC"."TEST_X_UNQ"
        fbsvcmgr STDOUT:gbak: ERROR:attempt to store duplicate value (visible to active transactions) in unique index "PUBLIC"."TEST_X_UNQ"
        fbsvcmgr STDOUT:gbak: ERROR:    Problematic key value is (<expression> = 0)
        fbsvcmgr STDERR:Database is not online due to failure to activate one or more indices.
        fbsvcmgr STDERR:-Run gfix -online to bring database online without active indices.
    """
    
    assert strip_white(expected_out) == strip_white(capsys.readouterr().out)
