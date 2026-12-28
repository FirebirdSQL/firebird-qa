#coding:utf-8

"""
ID:          issue-1497
ISSUE:       https://github.com/FirebirdSQL/firebird/issues/1497
TITLE:       DDL accepts default '' for a date type
DESCRIPTION:
    A constant DEFAULT was stored as written and converted only when an INSERT or a call used it,
    so the DDL passed and every later INSERT that needed the default failed. Test defines defaults
    their column, domain or parameter type can't hold - each DDL must fail - and defaults that
    are valid, which must still be accepted and used. ALTER TABLE checks a default against the
    column's type after all its clauses.
    Duplicates: #4455 (CORE-4128).
JIRA:        CORE-1075
NOTES:
    Confirmed bug on 6.0.0.2575-b84db08316: every bad default is accepted.
    Checked on 6.0.0.2575 with the fix (b84db08316 + fix/gh-1497).
"""

import pytest
from firebird.qa import *

db = db_factory()

test_script = """
    set list on;
    -- the issue's statement and the duplicate's
    create table t_1497 (id int, fromdate date default '');
    create domain d_4455 smallint default 'foo';
    -- the other places a default is defined
    create table t_range (s smallint default 99999);
    create table t_long (c varchar(3) default 'abcd');
    create table t_host (id int);
    alter table t_host add d date default 'x';
    alter table t_host add i int;
    alter table t_host alter i set default 'abc';
    create domain d_ok smallint;
    alter domain d_ok set default 'abc';
    create procedure p_bad (a date = 'yesterday-ish') as begin end;
    set term ^;
    create function f_bad (a boolean = 'maybe') returns int as begin return 1; end^
    set term ;^
    commit;

    -- valid defaults are still accepted and used
    create table t_good (
        id int,
        d date default 'today',
        ts timestamp default 'now',
        s smallint default -32768,
        n numeric(5,2) default 1.234,
        third numeric(9,2) default 0.333333333333333333333,
        b boolean default 'true',
        u varchar(63) default user,
        bl blob sub_type text default 'any text'
    );
    create domain d_widen smallint;
    alter domain d_widen set default 99999 type int;
    commit;

    -- ALTER TABLE checks a default against the column's type after the whole statement
    create table t_alter (id int, c varchar(1) character set ascii, e varchar(1) character set ascii);
    commit;
    alter table t_alter alter c set default 'xx', alter c type varchar(2) character set ascii;
    alter table t_alter alter e set default 'xxx', alter e type varchar(2) character set ascii;
    commit;
    insert into t_good (id) values (1);
    select s, n, third, b, cast(bl as varchar(10)) as bl, iif(d = current_date, 'ok', 'bad') as d_today from t_good;
    insert into t_alter (id) values (1);
    select c from t_alter;
"""

act = isql_act('db', test_script, substitutions = [('[ \t]+', ' ')])

expected_stdout = """
    Statement failed, SQLSTATE = 22018
    unsuccessful metadata update
    -CREATE TABLE "PUBLIC"."T_1497" failed
    -conversion error from string ""
    Statement failed, SQLSTATE = 22018
    unsuccessful metadata update
    -CREATE DOMAIN "PUBLIC"."D_4455" failed
    -conversion error from string "foo"
    Statement failed, SQLSTATE = 22003
    unsuccessful metadata update
    -CREATE TABLE "PUBLIC"."T_RANGE" failed
    -arithmetic exception, numeric overflow, or string truncation
    -numeric value is out of range
    Statement failed, SQLSTATE = 22001
    unsuccessful metadata update
    -CREATE TABLE "PUBLIC"."T_LONG" failed
    -arithmetic exception, numeric overflow, or string truncation
    -string right truncation
    -expected length 3, actual 4
    Statement failed, SQLSTATE = 22018
    unsuccessful metadata update
    -ALTER TABLE "PUBLIC"."T_HOST" failed
    -conversion error from string "x"
    Statement failed, SQLSTATE = 22018
    unsuccessful metadata update
    -ALTER TABLE "PUBLIC"."T_HOST" failed
    -conversion error from string "abc"
    Statement failed, SQLSTATE = 22018
    unsuccessful metadata update
    -ALTER DOMAIN "PUBLIC"."D_OK" failed
    -conversion error from string "abc"
    Statement failed, SQLSTATE = 22018
    CREATE PROCEDURE "PUBLIC"."P_BAD" failed
    -conversion error from string "yesterday-ish"
    Statement failed, SQLSTATE = 22018
    CREATE FUNCTION "PUBLIC"."F_BAD" failed
    -conversion error from string "maybe"
    Statement failed, SQLSTATE = 22001
    unsuccessful metadata update
    -ALTER TABLE "PUBLIC"."T_ALTER" failed
    -arithmetic exception, numeric overflow, or string truncation
    -string right truncation
    -expected length 2, actual 3

    S                               -32768
    N                               1.23
    THIRD                           0.33
    B                               <true>
    BL                              any text
    D_TODAY                         ok



    C                               xx
"""

@pytest.mark.version('>=6.0')
def test_1(act: Action):
    act.expected_stdout = expected_stdout
    act.execute(combine_output = True)
    assert act.clean_stdout == act.clean_expected_stdout
