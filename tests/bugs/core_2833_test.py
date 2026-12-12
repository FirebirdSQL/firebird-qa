#coding:utf-8

"""
ID:          issue-3219
ISSUE:       3219
TITLE:       Changing data that affects an expression index that contains references to null date fields fails
DESCRIPTION:
JIRA:        CORE-2833
FBTEST:      bugs.core_2833
NOTES:
    [13.05.2023] pzotov
    Added 'combine_output = True' (otherwise error message remains unclear:
    "firebird.qa.plugin.ExecutionError: Test script execution failed").
    [08.12.2026]
    Changed for #9420: 6.x refuses an index expression that depends on the session
    (https://github.com/FirebirdSQL/firebird/issues/9420), and CURRENT_DATE is what this bug was about,
    so there is no session-independent rewrite. The index is now created by the test script instead of
    the init script: 3.x-5.x create it as before; 6.x expects the refusal, then runs the same updates
    without the index.
"""

import pytest
from firebird.qa import *

init_script = """
    recreate table policen_order (
        id integer not null,
        vstatus integer,
        ablauf date,
        vstorno integer,
        storno date
    );
    alter table policen_order add constraint pk_new_table primary key (id);

    set term ^;
    execute block as
    begin
        execute statement 'drop sequence gen_policen_order_id';
    when any do begin end
    end
    ^
    set term ;^
    commit;
    create generator gen_policen_order_id;
    commit;

    set term ^;
    create or alter trigger policen_order_bi for policen_order
    active before insert position 0 as
    begin
      if (new.id is null) then
        new.id = gen_id(gen_policen_order_id,1);
    end
    ^
    set term ;^
    commit;

    -- insert some data with null dates
    insert into policen_order (id, vstatus, ablauf, vstorno, storno)
                       values (2, 1, null, null, null);
    insert into policen_order (id, vstatus, ablauf, vstorno, storno)
                       values (3, 2, null, null, null);
    insert into policen_order (id, vstatus, ablauf, vstorno, storno)
                       values (4, 3, null, null, null);
    commit;
"""

db = db_factory(init=init_script)

test_script = """
    -- now let's create an obscure index
    -- (6.x refuses it: CURRENT_DATE depends on the session, see #9420)

    create index idx_policen_order_bit_vstatus on policen_order
    computed by
    (
        case
            when policen_order.vstatus=1 then 64 -- anbahnung
            when policen_order.vstatus=7 then 32 -- da
            when policen_order.vstatus=8 then 16 -- angebot
            when policen_order.vstatus=0 then 8 -- vertrag
            when policen_order.vstatus=3 then 8 -- vertrag
            when policen_order.vstatus=4 then 8 -- vertrag
            when policen_order.vstatus=5 then 8 -- vertrag
            when policen_order.vstatus=6 then 8 -- vertrag
            when policen_order.vstatus=2 then 4 -- fremdvertrag
            else 0
        end
        +
        case
            when
                coalesce(policen_order.ablauf, current_date+1)<=current_date
                or
                policen_order.vstorno=1
                and coalesce(policen_order.storno, current_date+1) <= current_date
            then 2
            else 0
        end
    );
    commit;

    set bail on;
    set list on;

    update policen_order set vstatus = 8 where id = 2;
    commit;
    set count on;
    select * from policen_order order by id;
    set count off;

    update policen_order set vstatus = 2 where id = 2;
    commit;
    set count on;
    select * from policen_order order by id;
    set count off;
"""

act = isql_act('db', test_script)

expected_stdout_5x = """
    ID                              2
    VSTATUS                         8
    ABLAUF                          <null>
    VSTORNO                         <null>
    STORNO                          <null>

    ID                              3
    VSTATUS                         2
    ABLAUF                          <null>
    VSTORNO                         <null>
    STORNO                          <null>

    ID                              4
    VSTATUS                         3
    ABLAUF                          <null>
    VSTORNO                         <null>
    STORNO                          <null>
    Records affected: 3


    ID                              2
    VSTATUS                         2
    ABLAUF                          <null>
    VSTORNO                         <null>
    STORNO                          <null>

    ID                              3
    VSTATUS                         2
    ABLAUF                          <null>
    VSTORNO                         <null>
    STORNO                          <null>

    ID                              4
    VSTATUS                         3
    ABLAUF                          <null>
    VSTORNO                         <null>
    STORNO                          <null>
    Records affected: 3
"""

expected_stdout_6x = """
    Statement failed, SQLSTATE = 42000
    unsuccessful metadata update
    -CREATE INDEX "PUBLIC"."IDX_POLICEN_ORDER_BIT_VSTATUS" failed
    -Expression or condition of index "PUBLIC"."IDX_POLICEN_ORDER_BIT_VSTATUS" depends on the session (CURRENT_DATE)
""" + expected_stdout_5x

@pytest.mark.version('>=3')
def test_1(act: Action):
    act.expected_stdout = expected_stdout_5x if act.is_version('<6') else expected_stdout_6x
    act.execute(combine_output = True)
    assert act.clean_stdout == act.clean_expected_stdout

