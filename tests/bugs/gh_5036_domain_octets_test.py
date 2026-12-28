#coding:utf-8

"""
ID:          issue-5036-domain-octets
ISSUE:       https://github.com/FirebirdSQL/firebird/issues/5036
JIRA:        CORE-4730
TITLE:       A UTF8 column can't lose bytes when it changes to NONE through a domain, or to OCTETS
DESCRIPTION:
    Two cases that gh_5036_test.py doesn't cover: the change made through a domain, which is the form
    in the original ticket, and the change to OCTETS. A VARCHAR(8) CHARACTER SET UTF8 column holds up
    to 32 bytes. NONE and OCTETS keep the stored bytes, one character per byte, so changing it to a
    domain of VARCHAR(15) CHARACTER SET NONE, or to VARCHAR(15) CHARACTER SET OCTETS, must be refused
    with "must be at least 32 characters", and the rows must read back unchanged. A change to 32
    characters, through a domain or to OCTETS, is still allowed and keeps every byte.
NOTES:
    Confirmed bug on 6.0.0.1450-cbc687dbe7, before the fix 991799369 (FirebirdSQL/firebird#9430): both
    changes to 15 characters are accepted, and the 16-byte row then reads back as 15 bytes.
    Checked on 6.0.0.2626-1e3faa8d16 with the fix.
"""

import pytest
from firebird.qa import *

db = db_factory(charset = 'UTF8')

test_script = """
    set list on;
    create domain dm_none_15 varchar(15) character set none;
    create domain dm_none_32 varchar(32) character set none;
    create table test_dom(id int, s varchar(8) character set utf8);
    create table test_oct(id int, s varchar(8) character set utf8);
    commit;
    insert into test_dom(id, s) values(1, 'qwertyui');
    insert into test_dom(id, s) values(2, 'âêûėżöé');
    insert into test_dom(id, s) values(3, 'öüčřžéèê');
    insert into test_oct select * from test_dom;
    commit;

    -- Too few bytes: both must be refused.
    alter table test_dom alter column s type dm_none_15;
    commit;
    alter table test_oct alter column s type varchar(15) character set octets;
    commit;
    select 'dom' as t, id, char_length(s) as s_chars, octet_length(s) as s_octets from test_dom order by id;
    select 'oct' as t, id, char_length(s) as s_chars, octet_length(s) as s_octets from test_oct order by id;

    -- Room for 32 bytes: both are allowed and keep every byte.
    alter table test_dom alter column s type dm_none_32;
    commit;
    alter table test_oct alter column s type varchar(32) character set octets;
    commit;
    select 'dom' as t, id, char_length(s) as s_chars, octet_length(s) as s_octets from test_dom order by id;
    select 'oct' as t, id, char_length(s) as s_chars, octet_length(s) as s_octets from test_oct order by id;
"""

act = isql_act('db', test_script, substitutions = [('[ \t]+', ' ')])

expected_stdout = """
    Statement failed, SQLSTATE = 42000
    unsuccessful metadata update
    -ALTER TABLE "PUBLIC"."TEST_DOM" failed
    -New size specified for column "S" must be at least 32 characters.
    Statement failed, SQLSTATE = 42000
    unsuccessful metadata update
    -ALTER TABLE "PUBLIC"."TEST_OCT" failed
    -New size specified for column "S" must be at least 32 characters.
    T dom
    ID 1
    S_CHARS 8
    S_OCTETS 8
    T dom
    ID 2
    S_CHARS 7
    S_OCTETS 14
    T dom
    ID 3
    S_CHARS 8
    S_OCTETS 16
    T oct
    ID 1
    S_CHARS 8
    S_OCTETS 8
    T oct
    ID 2
    S_CHARS 7
    S_OCTETS 14
    T oct
    ID 3
    S_CHARS 8
    S_OCTETS 16
    T dom
    ID 1
    S_CHARS 8
    S_OCTETS 8
    T dom
    ID 2
    S_CHARS 14
    S_OCTETS 14
    T dom
    ID 3
    S_CHARS 16
    S_OCTETS 16
    T oct
    ID 1
    S_CHARS 8
    S_OCTETS 8
    T oct
    ID 2
    S_CHARS 14
    S_OCTETS 14
    T oct
    ID 3
    S_CHARS 16
    S_OCTETS 16
"""

@pytest.mark.version('>=6.0')
def test_1(act: Action):
    act.expected_stdout = expected_stdout
    act.execute(combine_output = True)
    assert act.clean_stdout == act.clean_expected_stdout
