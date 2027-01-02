#coding:utf-8

"""
ID:          metacache.two-alters-one-transaction
TITLE:       A second ALTER of a function in the same transaction is the one that counts
DESCRIPTION:
    With AUTODDL OFF, a function is altered twice in one transaction, and the second ALTER changes
    what the first one set: the parameter list, or a PSQL body into an external (UDR) one. After
    COMMIT the function must have the second definition.
NOTES:
    Confirmed on 6.0.0.2626-1e3faa8d16: after two ALTERs that change the parameters, the function
    keeps the first ALTER's parameters ("wrong number of arguments" for the new call, while a call
    with the old count runs the new body); a PSQL ALTER followed by an ALTER to ENGINE UDR crashes.
    The second ALTER kept the transaction's mini-scanned cache version, which a reload doesn't
    refresh. 5.0.4 gives the second definition after COMMIT.
"""

import pytest
from firebird.qa import *

db = db_factory()

act = isql_act('db', substitutions = [('[ \t]+', ' ')])

expected_stdout = """
    SIGNATURE 6
    Statement failed, SQLSTATE = 07001
    Parameter mismatch for function "PUBLIC"."F"
    -Parameter Z has no default value and was not specified or was specified with DEFAULT
    EXTERNAL_BODY 6
"""

@pytest.mark.version('>=6.0')
def test_1(act: Action):
    test_sql = """
        set autoddl off;
        set list on;
        set term ^;
        create function f(x integer) returns integer as begin return x; end^
        create function g(n1 integer, n2 integer, n3 integer) returns integer as begin return -1; end^
        commit^

        alter function f(x integer, y integer) returns integer as begin return x + y; end^
        alter function f(x integer, y integer, z integer) returns integer as begin return x + y + z; end^
        commit^
        select f(1, 2, 3) as signature from rdb$database^
        select f(1, 2) as old_signature from rdb$database^

        alter function g(n1 integer, n2 integer, n3 integer) returns integer as begin return 0; end^
        alter function g(n1 integer, n2 integer, n3 integer) returns integer
            external name 'udrcpp_example!sum_args' engine udr^
        commit^
        select g(1, 2, 3) as external_body from rdb$database^
        set term ;^
    """
    act.expected_stdout = expected_stdout
    act.isql(switches = ['-q'], input = test_sql, combine_output = True)
    assert act.clean_stdout == act.clean_expected_stdout
