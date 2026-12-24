#coding:utf-8

"""
ID:          issue-1323
ISSUE:       https://github.com/FirebirdSQL/firebird/issues/1323
TITLE:       Request synchronization error with SUSPEND inside two exceptions handling blocks (specific and common)
DESCRIPTION:
    A handler that suspends must return its rows when the same block also has a later WHEN ANY (test_1).
    EXIT, LEAVE, CONTINUE and RETURN in such a handler must do their job too, and an error
    raised after them must still find its handler. The same goes for a handler with a nested block
    that handled its own error, and for a handler that raises to an outer block (test_2).
    A nested block like that inside an autonomous transaction must not crash the server (test_3).
JIRA:        CORE-3410
NOTES:
    ::: NB ::: test_3 crashes the server on builds without the fix (3.0.14, 4.0.7, 5.0.4 and 6.0.0.2610).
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


test_script_2 = """
    set list on;
    create exception exc_a 'a';
    create exception exc_b 'b';
    create table log (id int generated always as identity, msg varchar(30));
    create table src (id int);
    commit;
    insert into src values (1);
    insert into src values (2);
    commit;

    set term ^;
    create procedure sp_exit as
    begin
        begin
            exception exc_a;
            when exception exc_a do
            begin
                insert into log (msg) values ('exit: handler');
                exit;
            end
            when any do
                insert into log (msg) values ('exit: any');
        end
        insert into log (msg) values ('exit: after the block');
    end
    ^
    create procedure sp_leave as
        declare id int;
    begin
        for select id from src order by id into :id do
        begin
            begin
                exception exc_a;
                when exception exc_a do
                begin
                    insert into log (msg) values ('leave: handler');
                    leave;
                end
                when any do
                    insert into log (msg) values ('leave: any');
            end
            insert into log (msg) values ('leave: after the block');
        end
        insert into log (msg) values ('leave: after the loop');
    end
    ^
    create procedure sp_continue as
        declare id int;
    begin
        for select id from src order by id into :id do
        begin
            begin
                exception exc_a;
                when exception exc_a do
                begin
                    insert into log (msg) values ('continue: handler');
                    continue;
                end
                when any do
                    insert into log (msg) values ('continue: any');
            end
            insert into log (msg) values ('continue: after the block');
        end
        insert into log (msg) values ('continue: after the loop');
    end
    ^
    create procedure sp_next_error as
        declare id int;
    begin
        for select id from src where id = 1 into :id do
        begin
            exception exc_a;
            when exception exc_a do
                leave;
            when any do
            begin
            end
        end
        begin
            exception exc_b;
            when any do
                insert into log (msg) values ('next error: handled');
        end
    end
    ^
    create procedure sp_nested_block as
    begin
        begin
            exception exc_a;
            when exception exc_a do
            begin
                begin
                    exception exc_b;
                    when any do
                        insert into log (msg) values ('nested: inner handler');
                end
                insert into log (msg) values ('nested: rest of the handler');
                exit;
            end
            when any do
                insert into log (msg) values ('nested: any');
        end
        insert into log (msg) values ('nested: after the block');
    end
    ^
    create procedure sp_raise as
    begin
        begin
            begin
                exception exc_a;
                when exception exc_a do
                    exception exc_b;
                when any do
                    insert into log (msg) values ('raise: any');
            end
            insert into log (msg) values ('raise: inside');
            when exception exc_b do
                insert into log (msg) values ('raise: outer handler');
        end
        insert into log (msg) values ('raise: end');
    end
    ^
    create function fn_return returns int as
    begin
        begin
            exception exc_a;
            when exception exc_a do
                return 1;
            when any do
                insert into log (msg) values ('return: any');
        end
        return 2;
    end
    ^
    set term ;^
    commit;

    execute procedure sp_exit;
    execute procedure sp_leave;
    execute procedure sp_continue;
    execute procedure sp_next_error;
    execute procedure sp_nested_block;
    execute procedure sp_raise;
    select fn_return() as fn_result from rdb$database;
    select msg from log order by id;
"""

act_2 = isql_act('db', test_script_2, substitutions = [('[ \t]+', ' ')])

expected_stdout_2 = """
    FN_RESULT 1
    MSG exit: handler
    MSG leave: handler
    MSG leave: after the loop
    MSG continue: handler
    MSG continue: handler
    MSG continue: after the loop
    MSG next error: handled
    MSG nested: inner handler
    MSG nested: rest of the handler
    MSG raise: outer handler
    MSG raise: end
"""

@pytest.mark.version('>=6.0')
def test_2(act_2: Action):
    act_2.expected_stdout = expected_stdout_2
    act_2.execute(combine_output = True)
    assert act_2.clean_stdout == act_2.clean_expected_stdout


test_script_3 = """
    set list on;
    create exception exc_a 'a';
    create exception exc_b 'b';
    create table log (id int generated always as identity, msg varchar(30));
    commit;

    set term ^;
    create procedure sp_autonomous as
    begin
        begin
            exception exc_a;
            when exception exc_a do
            begin
                in autonomous transaction do
                begin
                    begin
                        exception exc_b;
                        when any do
                            insert into log (msg) values ('inner handler');
                    end
                    insert into log (msg) values ('rest of the transaction');
                end
                insert into log (msg) values ('rest of the handler');
            end
            when any do
                insert into log (msg) values ('any');
        end
        insert into log (msg) values ('after the block');
    end
    ^
    set term ;^
    commit;

    execute procedure sp_autonomous;
    commit;
    select msg from log order by id;
"""

act_3 = isql_act('db', test_script_3, substitutions = [('[ \t]+', ' ')])

expected_stdout_3 = """
    MSG inner handler
    MSG rest of the transaction
    MSG rest of the handler
    MSG after the block
"""

@pytest.mark.version('>=6.0')
def test_3(act_3: Action):
    act_3.expected_stdout = expected_stdout_3
    act_3.execute(combine_output = True)
    assert act_3.clean_stdout == act_3.clean_expected_stdout
