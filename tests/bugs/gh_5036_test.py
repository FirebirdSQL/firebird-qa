#coding:utf-8

"""
ID:          issue-5036
ISSUE:       https://github.com/FirebirdSQL/firebird/issues/5036
JIRA:        CORE-4730
TITLE:       ACTUAL capacity of field declared in character set UTF8 can be reduced by changing to character set NONE, table data are unavaliable after this
DESCRIPTION:
    A VARCHAR(8) CHARACTER SET UTF8 column holds up to 32 bytes. NONE and OCTETS keep the stored bytes, one
    character per byte, so changing the column to VARCHAR(15) in NONE (through a domain, as in the ticket) or
    OCTETS must be refused with "must be at least 32 characters", and the rows must stay readable. A change
    with room for 32 bytes is still allowed and the bytes are kept as they are.
NOTES:
    Confirmed bug on 6.0.0.2550-427c899: both changes are accepted, and the third row (16 bytes) then
    reads back as 15 of them.
    Checked on 6.0.0.2548-36fcb9c with the fix.
"""

import pytest
from firebird.qa import *

db = db_factory(charset = 'UTF8')

test_script = """
    set list on;
    create domain dm_none varchar(15) character set none;
    create table test(id int, s01 varchar(8) character set utf8);
    commit;
    insert into test(id, s01) values(1, 'qwertyui');
    insert into test(id, s01) values(2, 'âêûėżöé');
    insert into test(id, s01) values(3, 'öüčřžéèê');
    commit;

    alter table test alter column s01 type dm_none;
    commit;
    alter table test alter column s01 type varchar(15) character set octets;
    commit;
    select id, char_length(s01) as s01_chars, octet_length(s01) as s01_octets from test order by id;

    alter table test alter column s01 type varchar(32) character set none;
    commit;
    select id, char_length(s01) as s01_chars, octet_length(s01) as s01_octets from test order by id;
"""

act = isql_act('db', test_script, substitutions = [('[ \t]+', ' ')])

expected_stdout = """
    Statement failed, SQLSTATE = 42000
    unsuccessful metadata update
    -ALTER TABLE "PUBLIC"."TEST" failed
    -New size specified for column "S01" must be at least 32 characters.
    Statement failed, SQLSTATE = 42000
    unsuccessful metadata update
    -ALTER TABLE "PUBLIC"."TEST" failed
    -New size specified for column "S01" must be at least 32 characters.
    ID 1
    S01_CHARS 8
    S01_OCTETS 8
    ID 2
    S01_CHARS 7
    S01_OCTETS 14
    ID 3
    S01_CHARS 8
    S01_OCTETS 16
    ID 1
    S01_CHARS 8
    S01_OCTETS 8
    ID 2
    S01_CHARS 14
    S01_OCTETS 14
    ID 3
    S01_CHARS 16
    S01_OCTETS 16
"""

@pytest.mark.version('>=6.0')
def test_1(act: Action):
    act.expected_stdout = expected_stdout
    act.execute(combine_output = True)
    assert act.clean_stdout == act.clean_expected_stdout
