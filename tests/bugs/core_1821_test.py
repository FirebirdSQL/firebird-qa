#coding:utf-8

"""
ID:          issue-2251
ISSUE:       https://github.com/FirebirdSQL/firebird/issues/2251
TITLE:       Data type unknown error with CASE expression (CORE-1821)
DESCRIPTION:
    The report's statement, UPDATE ... SET acl = CASE WHEN id IN (1, 2) THEN ? ELSE ? END with ACL a text blob, failed at prepare
    with "Data type unknown": the parameters inside a searched CASE didn't take their type from the SET target.
    The test prepares it with sqlda_display + planonly and expects both parameters described as BLOB sub_type text, then runs it
    through EXECUTE STATEMENT with two strings, so the engine binds the parameters itself, and reads the values back.
NOTES:
    [07.12.2026] andrevanzuydam
        Fixed by 828c4017be ("Refactored searched CASE"), which turned searched CASE into a chain of
        ValueIfNodes; ValueIfNode::setParameterType (9b8171d5c1) passes the target's type to THEN and ELSE.
        First released in 3.0.0.
        Confirmed bug on 2.5.9.27139: "-804 / Data type unknown" at prepare and in EXECUTE STATEMENT; ACL stays NULL.
        6.0 prints the character set with its schema (SYSTEM.NONE), so the expected output is per version.
        Checked on 3.0.8 (embedded isql) and 6.0.0.2550.
    [28.12.2026] pzotov
        Checked on 6.0.0.2626-1e3faa8; 5.0.5.2084-e26b265; 4.0.8.3400-572294c; 3.0.15.33940-33ddb0c
"""

import pytest
from firebird.qa import *

db = db_factory(charset = 'NONE')

test_script = """
    set bail on;
    create table usergroup (id integer, acl blob sub_type text);
    commit;
    set bail off;

    set sqlda_display on;
    set planonly on;
    update usergroup set acl = case when id in (1, 2) then ? else ? end;
    set planonly off;
    set sqlda_display off;

    insert into usergroup (id) values (1);
    insert into usergroup (id) values (3);
    commit;
    set term ^;
    execute block as
    begin
        execute statement ('update usergroup set acl = case when id in (1, 2) then ? else ? end') ('first', 'second');
    end
    ^
    set term ;^
    commit;
    set list on;
    select id, cast(acl as varchar(10)) as acl_text from usergroup order by id;
"""

act = isql_act('db', test_script, substitutions = [('^((?!(SQLSTATE|sqltype|INPUT message|ID |ACL_TEXT|unknown)).)*$', ''), ('[ \t]+', ' ')])

expected_stdout_5x = """
    INPUT message field count: 2
    01: sqltype: 520 BLOB Nullable scale: 0 subtype: 1 len: 8 charset: 0 NONE
    02: sqltype: 520 BLOB Nullable scale: 0 subtype: 1 len: 8 charset: 0 NONE
    ID 1
    ACL_TEXT first
    ID 3
    ACL_TEXT second
"""

expected_stdout_6x = """
    INPUT message field count: 2
    01: sqltype: 520 BLOB Nullable scale: 0 subtype: 1 len: 8 charset: 0 SYSTEM.NONE
    02: sqltype: 520 BLOB Nullable scale: 0 subtype: 1 len: 8 charset: 0 SYSTEM.NONE
    ID 1
    ACL_TEXT first
    ID 3
    ACL_TEXT second
"""

@pytest.mark.version('>=3.0')
def test_1(act: Action):
    act.expected_stdout = expected_stdout_5x if act.is_version('<6') else expected_stdout_6x
    act.execute(combine_output = True)
    assert act.clean_stdout == act.clean_expected_stdout
