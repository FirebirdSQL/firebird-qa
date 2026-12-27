#coding:utf-8

"""
ID:          issue-9443
ISSUE:       https://github.com/FirebirdSQL/firebird/issues/9443
TITLE:       Error when calling a function from a package after executing ALTER PACKAGE
DESCRIPTION:
    A header-only ALTER PACKAGE leaves the package without a body. Calling one of its functions
    must then raise "Cannot execute function ... of the unimplemented package". The test also
    changes a function's signature in the header, and recreates the body afterwards to check
    that the new body is used.
NOTES:
    Confirmed crash on 6.0.0.2626-1e3faa8d16 (UdfCallNode::pass2 reads the missing output format
    of a function version left in reload state). 5.0.4 gives the "unimplemented package" error.
"""

import pytest
from firebird.qa import *

db = db_factory()

act = isql_act('db', substitutions = [('[ \t]+', ' ')])

expected_stdout = """
    BEFORE_ALTER 18
    Statement failed, SQLSTATE = 2F000
    Cannot execute function "F_N" of the unimplemented package "PUBLIC"."PK_D"
    Statement failed, SQLSTATE = 2F000
    Cannot execute function "F_N" of the unimplemented package "PUBLIC"."PK_D"
    AFTER_BODY 21
"""

@pytest.mark.version('>=6.0')
def test_1(act: Action):
    test_sql = """
        set list on;
        set term ^;
        create package pk_d as begin function f_n returns integer; end^
        create package body pk_d as begin function f_n returns integer as begin return 18; end end^
        commit^
        select pk_d.f_n() as before_alter from rdb$database^

        alter package pk_d as begin function f_n returns integer; end^
        commit^
        select pk_d.f_n() as after_alter from rdb$database^

        alter package pk_d as begin function f_n(x integer) returns integer; end^
        commit^
        select pk_d.f_n(1) as after_signature from rdb$database^

        create package body pk_d as begin function f_n(x integer) returns integer as begin return x + 20; end end^
        commit^
        select pk_d.f_n(1) as after_body from rdb$database^
        set term ;^
    """
    act.expected_stdout = expected_stdout
    act.isql(switches = ['-q'], input = test_sql, combine_output = True)
    assert act.clean_stdout == act.clean_expected_stdout
