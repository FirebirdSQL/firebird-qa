#coding:utf-8

"""
ID:          issue-8255
ISSUE:       https://github.com/FirebirdSQL/firebird/issues/8255
TITLE:       Catch possible stack overflow when preparing and compiling user statements
DESCRIPTION:
    Test generates SQL like 'select 1+1+1....+1 from rdb$database' and tries to execte it.
    Exception must raise instead of crash.
    Commits:
    * 4.x: https://github.com/FirebirdSQL/firebird/commit/04c586d4ea4bafb50818bcf7f46188afc67ab1c5 (20-sep-2024)
    * 5.x: https://github.com/FirebirdSQL/firebird/commit/f0670f90cc7d1fc93db22336fd43abc6d348e31e (18-sep-2024)
    * 6.x: https://github.com/FirebirdSQL/firebird/commit/6b445c0dc53f1c5778258bd673c0b61f6dd93a69 (20-sep-2024)
NOTES:
    [23.09.2024] pzotov
    Initially query contained expression of 15'000 terms ("1+1+1...+1") was used to check.
    This query causes 'stack overflow' only in FB 5.x and 6.x.
    But in FB 4.0.6.3156 it successfully COMPLETES calculation and issues result.
    For FB 4.x this 'threshold' is 16'287 (last number of terms where FB can evaluate result w/o 'stack overflow').
    Because of this, it was decided to increase number of terms to 100'000.
    Fix initially existed only for Windows, https://github.com/FirebirdSQL/firebird/pull/8255#issuecomment-2354781108
    On Linux this query crashed server. Checked on 6.0.0.466, 5.0.2.1513, 4.0.6.3156

    [30.12.2026] pzotov
    Removed Windows-only restriction after message from Anton Zuev, Redbase.
    Replaced expected error text after recent changes, see #9506, "Use RAII instead of try/catch in pass1_rse_impl".
    NOTE: on 4x SQLSTATE remains old = HY000, but error text changed to 5x/6x: "The statement is too deeply nested".
    Checked on 6.0.0.2636-28b1e94; 5.0.6.2090-ea2000c; 4.0.9.3401-008a376.
"""

from pathlib import Path
import platform
import pytest
from firebird.qa import *

db = db_factory()
act = python_act('db', substitutions=[('[ \t]+', ' '), ('After line \\d+.*', '')])

tmp_sql = temp_file('tmp_8255_non_ascii_ddl.sql')

@pytest.mark.skipif(platform.system() != 'Windows', reason='See ticket note: fix was only for Windows.')
@pytest.mark.version('>=4.0.6')
def test_1(act: Action, tmp_sql: Path, capsys):

    long_expr = '\n'.join( (
                              'select'
                             ,'+'.join( ('1') * 100000 )
                             ,'from rdb$database;'
                           )
                         )

    tmp_sql.write_bytes(long_expr.encode('utf-8'))

    act.isql(switches=['-q'], input_file=tmp_sql, combine_output = True, charset='win1251')

    expected_stdout_4x = """
        Statement failed, SQLSTATE = HY000    
        The statement is too deeply nested
    """

    expected_stdout_5x = """
        Statement failed, SQLSTATE = 54001
        The statement is too deeply nested
    """
    act.expected_stdout = expected_stdout_4x if act.is_version('<5') else expected_stdout_5x

    assert act.clean_stdout == act.clean_expected_stdout
