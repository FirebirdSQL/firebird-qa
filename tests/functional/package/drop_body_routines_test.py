#coding:utf-8

"""
ID:          package.drop-body-routines
TITLE:       Routines of a package can't be executed after DROP PACKAGE BODY
DESCRIPTION:
    After DROP PACKAGE BODY and COMMIT, the package's function and procedures have no body.
    Calling them from the same attachment must raise "Cannot execute ... of the unimplemented
    package", and a body created again afterwards must be the one that runs.
NOTES:
    Confirmed on 6.0.0.2626-1e3faa8d16: the dropped bodies keep running (18 for all three calls),
    in the dropping attachment and in others on the same SuperServer, until the database is closed.
    5.0.4 raises the "unimplemented package" errors.
"""

import pytest
from firebird.qa import *

db = db_factory()

act = isql_act('db', substitutions = [('[ \t]+', ' ')])

expected_stdout = """
    BEFORE_DROP 18
    Statement failed, SQLSTATE = 2F000
    Cannot execute function "F_N" of the unimplemented package "PUBLIC"."PK_D"
    Statement failed, SQLSTATE = 2F000
    Cannot execute procedure "P_N" of the unimplemented package "PK_D"
    Statement failed, SQLSTATE = 2F000
    Cannot execute procedure "P_S" of the unimplemented package "PUBLIC"."PK_D"
    F_NEW 19
    R 19
    S_NEW 19
"""

@pytest.mark.version('>=6.0')
def test_1(act: Action):
    test_sql = """
        set list on;
        set term ^;
        create package pk_d as begin
            function f_n returns integer;
            procedure p_n returns (r integer);
            procedure p_s returns (r integer);
        end^
        create package body pk_d as begin
            function f_n returns integer as begin return 18; end
            procedure p_n returns (r integer) as begin r = 18; end
            procedure p_s returns (r integer) as begin r = 18; suspend; end
        end^
        commit^
        select pk_d.f_n() as before_drop from rdb$database^

        drop package body pk_d^
        commit^
        select pk_d.f_n() as after_drop from rdb$database^
        execute procedure pk_d.p_n^
        select r as s_after_drop from pk_d.p_s^

        create package body pk_d as begin
            function f_n returns integer as begin return 19; end
            procedure p_n returns (r integer) as begin r = 19; end
            procedure p_s returns (r integer) as begin r = 19; suspend; end
        end^
        commit^
        select pk_d.f_n() as f_new from rdb$database^
        execute procedure pk_d.p_n^
        select r as s_new from pk_d.p_s^
        set term ;^
    """
    act.expected_stdout = expected_stdout
    act.isql(switches = ['-q'], input = test_sql, combine_output = True)
    assert act.clean_stdout == act.clean_expected_stdout
