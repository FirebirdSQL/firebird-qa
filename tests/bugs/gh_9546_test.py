#coding:utf-8

"""
ID:          issue-NNNN
ISSUE:       https://github.com/FirebirdSQL/firebird/issues/NNNN
TITLE:       A failed ALTER of a routine undoes the earlier ALTER of it in the same transaction
DESCRIPTION:
    With AUTODDL OFF, a routine is altered (it returns 20 instead of 18), then a second ALTER of it
    fails (its body names an unknown column), then the transaction commits. The first ALTER must
    stand: the routine returns 20 in the transaction, after the COMMIT in the same attachment, and
    in a new attachment. Checked for a function, a procedure and a packaged function (RECREATE
    PACKAGE BODY).
    6.0 rolled back every cache version of the routine that the transaction had made when the
    second statement failed, the first ALTER's included, so the attachment (and, in SuperServer,
    every attachment) kept running 18 after the COMMIT while RDB$FUNCTIONS held the new body.
NOTES:
    Confirmed on 6.0.0.2626-1e3faa8d16: 18 in the transaction and after the COMMIT, 20 only in a new
    attachment after the database was closed. Since the metadata cache merge cbc687dbe7; its parent
    5a65d481da and 5.0.4 give 20 after the COMMIT (5.0 runs 18 inside the transaction, its cache
    isn't transactional, so the test starts at 6.0).
"""

import pytest
from firebird.qa import *

db = db_factory()

act = isql_act('db', substitutions = [('[ \t]+', ' '), ('-At line .*', '')])

expected_stdout = """
    Statement failed, SQLSTATE = 42S22
    unsuccessful metadata update
    -ALTER FUNCTION "PUBLIC"."F" failed
    -Dynamic SQL Error
    -SQL error code = -206
    -Column unknown
    -"NO_SUCH_COLUMN"
    FUNC_IN_TX 20
    Statement failed, SQLSTATE = 42S22
    unsuccessful metadata update
    -ALTER PROCEDURE "PUBLIC"."P" failed
    -Dynamic SQL Error
    -SQL error code = -206
    -Column unknown
    -"NO_SUCH_COLUMN"
    PROC_IN_TX 20
    Statement failed, SQLSTATE = 42S22
    unsuccessful metadata update
    -RECREATE PACKAGE BODY "PUBLIC"."PK" failed
    -Dynamic SQL Error
    -SQL error code = -206
    -Column unknown
    -"NO_SUCH_COLUMN"
    PKG_IN_TX 20
    FUNC_AFTER_COMMIT 20
    PROC_AFTER_COMMIT 20
    PKG_AFTER_COMMIT 20
    FUNC_NEW_ATTACHMENT 20
    PROC_NEW_ATTACHMENT 20
    PKG_NEW_ATTACHMENT 20
"""

@pytest.mark.version('>=6.0')
def test_1(act: Action):
    test_sql = f"""
        set list on;
        set autoddl off;
        set term ^;
        create function f returns integer as begin return 18; end^
        create procedure p returns (r integer) as begin r = 18; suspend; end^
        create package pk as begin function f returns integer; end^
        create package body pk as begin function f returns integer as begin return 18; end end^
        commit^

        alter function f returns integer as begin return 20; end^
        alter function f returns integer as begin return (select no_such_column from rdb$database); end^
        select f() as func_in_tx from rdb$database^

        alter procedure p returns (r integer) as begin r = 20; suspend; end^
        alter procedure p returns (r integer) as begin r = (select no_such_column from rdb$database); suspend; end^
        select r as proc_in_tx from p^

        recreate package body pk as begin function f returns integer as begin return 20; end end^
        recreate package body pk as begin function f returns integer as begin return (select no_such_column from rdb$database); end end^
        select pk.f() as pkg_in_tx from rdb$database^
        commit^

        select f() as func_after_commit from rdb$database^
        select r as proc_after_commit from p^
        select pk.f() as pkg_after_commit from rdb$database^
        commit^

        connect '{act.db.dsn}' user '{act.db.user}' password '{act.db.password}'^
        select f() as func_new_attachment from rdb$database^
        select r as proc_new_attachment from p^
        select pk.f() as pkg_new_attachment from rdb$database^
    """
    act.expected_stdout = expected_stdout
    act.isql(switches = ['-q'], input = test_sql, combine_output = True)
    assert act.clean_stdout == act.clean_expected_stdout
