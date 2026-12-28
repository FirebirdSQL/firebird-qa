#coding:utf-8

"""
ID:          issue-5872
ISSUE:       https://github.com/FirebirdSQL/firebird/issues/5872
TITLE:       Add expression index name to exception message if computation failed (CORE-5606)
DESCRIPTION:
NOTES:
    [24.08.2020]
        Changed sequence of actions: one statement must violate requirements of only ONE index.
        Before this statement:
          insert into test(id, int_col_x, int_col_y, txt_col) values( 4, 3, -7, 'qwerty' );
        -- did violate TWO indices: test_eval3 and test_eval5.
        The order of which of them will raise first is undefined, so this test could fail because of appearance
        "wrong" index name in its STDERR. Detected on 4.0.0.2173. Discussed with hvlad, letter 23.08.2020 16:58.
    [08.12.2026] andrevanzuydam, pzotov
        See https://github.com/FirebirdSQL/firebird/issues/9420
        Changed for "#9420: CREATE INDEX in 6.x refuses an expression that depends on the session" (if it will be merged):
        RDB$GET_CONTEXT must not be used.
        Index TEST_EVAL3 now uses DATEADD(txt_col), result this function does not depend on variable session attributes.
    [28.12.2026] pzotov
        Replacement was suggested in https://github.com/FirebirdSQL/firebird-qa/pull/80 
        Prior version of this test was replaced: the problem shown in the issue #5872 has no link with PR#9420.
        Checked on 6.0.0.2626-1e3faa8; 5.0.5.2084-e26b265; 4.0.8.3400-572294c
"""

import pytest
from firebird.qa import *

db = db_factory()

test_script = """
    recreate table test(
      id int
      ,int_col_x int
      ,int_col_y int
      ,dbl_col double precision
      ,txt_col varchar(12) default 'FOO/BAR'
    );
    create index test_eval1 on test computed by ( int_col_x/id );
    insert into test(id, int_col_x) values(0, 1);
    rollback;
    drop index test_eval1;

    create index test_eval2 on test computed by ( log10(dbl_col-15) );
    insert into test(id, dbl_col) values(1, 12);
    rollback;
    drop index test_eval2;

    create index test_eval3 on test computed by ( dateadd(1 day to txt_col) );
    insert into test(id, txt_col) values(2, '29.02.2027');
    rollback;
    drop index test_eval3;

    create index test_eval4 on test computed by ( mod(int_col_x , (int_col_y-int_col_x) ) );
    insert into test(id, int_col_x, int_col_y) values(3, 10, 10);
    rollback;
    drop index test_eval4;

    create index test_eval5 on test computed by ( substring(txt_col from int_col_x for id+int_col_y)  );
    insert into test(id, int_col_x, int_col_y, txt_col) values( 4, 3, -7, 'qwerty' );
    drop index test_eval5;

    set count on;
    set list on;
    select id, txt_col from test;
"""

act = isql_act('db', test_script)

expected_stdout_5x = """
    Statement failed, SQLSTATE = 22012
    Expression evaluation error for index "TEST_EVAL1" on table "TEST"
    -arithmetic exception, numeric overflow, or string truncation
    -Integer divide by zero.  The code attempted to divide an integer value by an integer divisor of zero.

    Statement failed, SQLSTATE = 42000
    Expression evaluation error for index "TEST_EVAL2" on table "TEST"
    -expression evaluation not supported
    -Argument for LOG10 must be positive

    Statement failed, SQLSTATE = 42000
    Expression evaluation error for index "TEST_EVAL3" on table "TEST"
    -expression evaluation not supported
    -Invalid data type in addition of part to DATE/TIME/TIMESTAMP in DATEADD

    Statement failed, SQLSTATE = 22012
    Expression evaluation error for index "TEST_EVAL4" on table "TEST"
    -arithmetic exception, numeric overflow, or string truncation
    -Integer divide by zero.  The code attempted to divide an integer value by an integer divisor of zero.

    Statement failed, SQLSTATE = 22011
    Expression evaluation error for index "TEST_EVAL5" on table "TEST"
    -Invalid length parameter -3 to SUBSTRING. Negative integers are not allowed.
    Records affected: 0
"""

expected_stdout_6x = """
    Statement failed, SQLSTATE = 22012
    Expression evaluation error for index "PUBLIC"."TEST_EVAL1" on table "PUBLIC"."TEST"
    -arithmetic exception, numeric overflow, or string truncation
    -Integer divide by zero.  The code attempted to divide an integer value by an integer divisor of zero.

    Statement failed, SQLSTATE = 42000
    Expression evaluation error for index "PUBLIC"."TEST_EVAL2" on table "PUBLIC"."TEST"
    -expression evaluation not supported
    -Argument for LOG10 must be positive

    Statement failed, SQLSTATE = 42000
    Expression evaluation error for index "PUBLIC"."TEST_EVAL3" on table "PUBLIC"."TEST"
    -expression evaluation not supported
    -Invalid data type in addition of part to DATE/TIME/TIMESTAMP in DATEADD

    Statement failed, SQLSTATE = 22012
    Expression evaluation error for index "PUBLIC"."TEST_EVAL4" on table "PUBLIC"."TEST"
    -arithmetic exception, numeric overflow, or string truncation
    -Integer divide by zero.  The code attempted to divide an integer value by an integer divisor of zero.

    Statement failed, SQLSTATE = 22011
    Expression evaluation error for index "PUBLIC"."TEST_EVAL5" on table "PUBLIC"."TEST"
    -Invalid length parameter -3 to SUBSTRING. Negative integers are not allowed.
    Records affected: 0
"""

@pytest.mark.version('>=4.0')
def test_1(act: Action):
    
    act.expected_stdout = expected_stdout_5x if act.is_version('<6') else expected_stdout_6x
    act.execute(combine_output = True)
    assert act.clean_stdout == act.clean_expected_stdout
