# coding:utf-8
"""
ID:          utilites.gstat.tablespace.test_data_page
TITLE:       Checking retrieval of data pages statistics in a user tablespaces via gstat.
DESCRIPTION: 
    The test checks 2 ways of retrieving statistics:
    - via direct launch of gstat with -d and -ts keys
    - via the service manager with sts_data_pages and sts_user_tablespaces options
    Both methods should produce identical results.
NOTES:
    [11.12.2026] pzotov
    Bug did exist in snapshots before #b798e2f: DB file remained opened after test finish,
    change DB state to 'full shutdown' did not help. Teardown had a problem with deleting DB.
    Fix: https://github.com/FirebirdSQL/firebird/commit/b798e2ffd1203acd9d7e99df93c172f8226da8d6
    (use-after-free when closing tablespace files in gstat).
    Checked on 6.0.0.2565-b798e2f (SS and CS).
"""
import locale
import pytest
import time
from firebird.qa import *

init_script = """
    CREATE TABLESPACE TS1 FILE './test1.dat';
    CREATE TABLESPACE TS2 FILE './test2.dat';
    create table TEST(STR CHAR(1500)) IN TABLESPACE TS2;
    commit;
"""

db = db_factory(init=init_script)

act = python_act('db', substitutions=[(r'"PUBLIC"."TEST" \(\d+\)', '"PUBLIC"."TEST" (X)')])

expected_stdout = """
    "PUBLIC"."TEST" (X)
    Tablespace: TS2
    Primary pointer page: 3, Index root page: 4
    Pointer pages: 1, data page slots: 0
    Data pages: 0, average fill: 0%
    Primary pages: 0, secondary pages: 0, swept pages: 0
    Empty pages: 0, full pages: 0
    
    Fill distribution:
        0 - 19% = 0
        20 - 39% = 0
        40 - 59% = 0
        60 - 79% = 0
        80 - 99% = 0
"""

@pytest.mark.version('>=6.0')
def test_1(act: Action, gstat_helpers):
    for method in ('gstat', 'svcmgr'):
        if method == 'gstat':
            act.gstat(switches=[act.db.db_path, '-d', '-ts'], connect_db=False)
        else:
            act.svcmgr(switches=['-action_db_stats', 'dbname', act.db.db_path, 'sts_data_pages', 'sts_user_tablespaces'])
        
        stats = gstat_helpers.get_full_stat(act.stdout, 'Analyzing database pages')
        act.expected_stdout = expected_stdout
        act.stdout = stats
        assert act.clean_stdout == act.clean_expected_stdout, f"Method: {method}"
        act.reset()
