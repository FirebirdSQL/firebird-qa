# coding:utf-8
"""
ID:          utilites.gstat.tablespace.test_ts_not_found
TITLE:       Checking retrieval of statistics for non-existent ts name
DESCRIPTION: 
    The test checks 2 ways of retrieving statistics:
    - via direct launch of gstat with the -ts key
    - via the service manager with the sts_tablespace option
    Specify a name of the non-existent tablespace as the value.
    Both methods should produce identical errors.
NOTES:
    [11.12.2026] pzotov
    Bug did exist in snapshots before #b798e2f: DB file remained opened after test finish,
    change DB state to 'full shutdown' did not help. Teardown had a problem with deleting DB.
    Fix: https://github.com/FirebirdSQL/firebird/commit/b798e2ffd1203acd9d7e99df93c172f8226da8d6
    (use-after-free when closing tablespace files in gstat).
    Checked on 6.0.0.2565-b798e2f (SS and CS).
"""

import pytest
from firebird.qa import *

init_script = """
    CREATE TABLESPACE TS1 FILE './test1.dat';
    CREATE TABLESPACE TS2 FILE './test2.dat';
    create table TEST(STR CHAR(1500));
    commit;
    create INDEX IDX_TEST on TEST(STR) IN TABLESPACE TS1;
    commit;
"""

db = db_factory(init=init_script)
act = python_act('db')

expected_stderr = """
tablespace TS3 not found
"""

@pytest.mark.version('>=6.0')
def test_1(act: Action):
    for method in ('gstat', 'svcmgr'):
        act.reset()
        act.expected_stderr = expected_stderr
        if method == 'gstat':
            act.gstat(switches=[act.db.db_path, '-ts', 'TS3'], connect_db=False)
        else:
            act.svcmgr(switches=['-action_db_stats', 'dbname', act.db.db_path, 'sts_tablespace', 'TS3'])
    
        assert act.clean_stderr == act.clean_expected_stderr, f"Method: {method}"
