#coding:utf-8

"""
ID:          issue-1323
ISSUE:       https://github.com/FirebirdSQL/firebird/issues/1323
TITLE:       Request synchronization error with SUSPEND inside two exceptions handling blocks (specific and common)
DESCRIPTION:
    A handler that suspends must return its rows when the same block also has a later WHEN ANY.
JIRA:        CORE-3410
NOTES:
    Without the fix 3.0.14, 4.0.7 and 5.0.4 raise 'request synchronization error',
    and 6.0.0.2610 (ab8ca77) returns no rows and no error.
    WHEN ANY also runs after a handler that doesn't suspend (see #3643): that is not checked here.
"""

import pytest
from firebird.qa import *

db = db_factory()

test_script = """
    set list on;
    create exception exc_a 'a';
    create exception exc_b 'b';
    create table src (id int);
    commit;
    insert into src values (1);
    insert into src values (2);
    insert into src values (3);
    commit;

    set term ^;
    create procedure sp_two_rows returns (msg varchar(20)) as
    begin
        exception exc_a;
        when exception exc_a do
        begin
            msg = 'specific, row 1';
            suspend;
            msg = 'specific, row 2';
            suspend;
        end
        when any do
        begin
            msg = 'any';
            suspend;
        end
    end
    ^
    create procedure sp_loop returns (id int, msg varchar(20)) as
    begin
        for select id from src order by id into :id do
        begin
            if (mod(id, 2) = 1) then
                exception exc_a;
            msg = 'no error';
            suspend;

            when exception exc_a do
            begin
                msg = 'handled';
                suspend;
            end
            when any do
            begin
                msg = 'any';
                suspend;
            end
        end
    end
    ^
    create procedure sp_nested returns (msg varchar(20)) as
    begin
        begin
            exception exc_a;
            when exception exc_a do
            begin
                msg = 'inner';
                suspend;
                exception exc_b;
            end
            when any do
            begin
                msg = 'inner any';
                suspend;
            end
        end
        when exception exc_b do
        begin
            msg = 'outer';
            suspend;
        end
    end
    ^
    create procedure sp_outer_suspends returns (msg varchar(20)) as
    begin
        begin
            exception exc_a;
            when exception exc_a do
                exception exc_b;
            when any do
            begin
                msg = 'inner any';
                suspend;
            end
        end
        when exception exc_b do
        begin
            msg = 'outer, row 1';
            suspend;
            msg = 'outer, row 2';
            suspend;
        end
    end
    ^
    create procedure sp_exit returns (msg varchar(20)) as
    begin
        begin
            exception exc_a;
            when exception exc_a do
            begin
                msg = 'before exit';
                suspend;
                exit;
            end
            when any do
            begin
                msg = 'any';
                suspend;
            end
        end
        msg = 'after exit';
        suspend;
    end
    ^
    set term ;^
    commit;

    select msg from sp_two_rows;
    select id, msg from sp_loop;
    select msg from sp_nested;
    select msg from sp_outer_suspends;
    select msg from sp_exit;
"""

act = isql_act('db', test_script, substitutions = [('[ \t]+', ' ')])

expected_stdout = """
    MSG specific, row 1
    MSG specific, row 2
    ID 1
    MSG handled
    ID 2
    MSG no error
    ID 3
    MSG handled
    MSG inner
    MSG outer
    MSG outer, row 1
    MSG outer, row 2
    MSG before exit
"""

@pytest.mark.version('>=6.0')
def test_1(act: Action):
    act.expected_stdout = expected_stdout
    act.execute(combine_output = True)
    assert act.clean_stdout == act.clean_expected_stdout
