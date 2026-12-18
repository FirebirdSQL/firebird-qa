#coding:utf-8

"""
ID:          issue-5748
ISSUE:       https://github.com/FirebirdSQL/firebird/issues/5748
TITLE:       Parameter type inference does not work with explicit cast around CASE
DESCRIPTION:
    A CAST around a CASE (or IIF) must hand its target type to the parameters inside it, the way
    a comparison already hands the column's type to a CASE without the CAST. Checks the parameter
    descriptions with sqlda_display, then runs the reporter's statement through EXECUTE STATEMENT
    so the engine passes the values in the described types.
JIRA:        CORE-5478
NOTES:
    Confirmed bug on 6.0.0.2561-991799369b: "Data type unknown" for both statements with a CAST.
    Checked on 6.0.0.2561-991799369b with the fix for this issue applied.
    The last two statements must keep the types they have without the fix: a CASE with a typed
    branch keeps its own type, and a named parameter takes its type from its later use.
"""

import pytest
from firebird.qa import *

db = db_factory()

test_script = """
    create table test_inference (id integer, value1 varchar(50));
    insert into test_inference values (1, 'a');
    commit;

    set planonly;
    set sqlda_display on;
    -- works without the CAST: the parameters take the column's type
    select id from test_inference where value1 = case when 1 = 1 then ? else ? end;
    -- the reporter's statement: both parameters must be VARCHAR(255)
    select id from test_inference where value1 = cast(case when 1 = 1 then ? else ? end as varchar(255));
    select cast(iif(id = 1, ?, ?) as integer) from test_inference;
    select cast(case when 1 = 1 then ? else value1 end as integer) from test_inference;
    select id from test_inference where cast(case when 1 = 1 then :a else :a end as varchar(10)) = 'x' and id = :a;
    set sqlda_display off;
    set planonly;

    set list on;
    set term ^;
    execute block returns (r integer) as
    begin
        execute statement ('select id from test_inference where value1 = cast(case when 1 = 1 then ? else ? end as varchar(255))') ('a', 'b') into r;
        suspend;
    end^
    set term ;^
"""

act = isql_act('db', test_script, substitutions = [('^((?!(SQLSTATE|sqltype|^\\s*R\\s)).)*$', ''), ('[ \t]+', ' ')])

expected_stdout = """
    01: sqltype: 448 VARYING Nullable scale: 0 subtype: 0 len: 50 charset: 0 SYSTEM.NONE
    02: sqltype: 448 VARYING Nullable scale: 0 subtype: 0 len: 50 charset: 0 SYSTEM.NONE
    01: sqltype: 496 LONG Nullable scale: 0 subtype: 0 len: 4
    01: sqltype: 448 VARYING Nullable scale: 0 subtype: 0 len: 255 charset: 0 SYSTEM.NONE
    02: sqltype: 448 VARYING Nullable scale: 0 subtype: 0 len: 255 charset: 0 SYSTEM.NONE
    01: sqltype: 496 LONG Nullable scale: 0 subtype: 0 len: 4
    01: sqltype: 496 LONG Nullable scale: 0 subtype: 0 len: 4
    02: sqltype: 496 LONG Nullable scale: 0 subtype: 0 len: 4
    01: sqltype: 496 LONG Nullable scale: 0 subtype: 0 len: 4
    01: sqltype: 448 VARYING Nullable scale: 0 subtype: 0 len: 50 charset: 0 SYSTEM.NONE
    01: sqltype: 496 LONG Nullable scale: 0 subtype: 0 len: 4
    01: sqltype: 496 LONG Nullable scale: 0 subtype: 0 len: 4
    01: sqltype: 496 LONG Nullable scale: 0 subtype: 0 len: 4
    R 1
"""

@pytest.mark.version('>=6.0')
def test_1(act: Action):
    act.expected_stdout = expected_stdout
    act.execute(combine_output = True)
    assert act.clean_stdout == act.clean_expected_stdout
