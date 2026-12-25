#coding:utf-8

"""
ID:          issue-5629
ISSUE:       https://github.com/FirebirdSQL/firebird/issues/5629
TITLE:       OVERLAY with binary blob - data corruption
DESCRIPTION:
    OVERLAY read its blob arguments with a descriptor that is only set once the first result is made.
    On the first call it was still empty, so a binary blob was read through the binary-to-text filter and every byte came back
    as '.', and a text blob in another character set wasn't transliterated into the result's.
    Later rows were right, so the first row of every query was wrong.
    Each result below is compared in full with the same value built from SUBSTRING and ||, on the first row, on every row,
    and in a single-row query.
NOTES:
    [26.12.2026] pzotov
    Test was suggested by Andre van Zuydam (andrevanzuydam), see: https://github.com/FirebirdSQL/firebird-qa/pull/67
    Minor changes were added here (changed format of DESCRIPTION lines, blob column renaming).
    Confirmed bug on 6.0.0.2614-e7dd21d: the first row of each binary case differs, the charset case returns the ISO8859_1 bytes
    untransliterated (10 bytes instead of 12) raising SQLSTATE = 22000 Malformed string.
    Checked on 6.0.0.2619-4d1a8c6.
"""

import pytest
from firebird.qa import *

db = db_factory(charset = 'utf8')

test_script = """
    set list on;
    create table users (id int, access_mask blob sub_type binary);
    commit;
    set term ^;
    execute block as
        declare s varchar(500) character set octets = '';
        declare i int = 0;
    begin
        while (i < 403) do
        begin
            s = s || ascii_char(mod(i, 2));
            i = i + 1;
        end
        insert into users values (1, :s);
        insert into users values (2, substring(:s from 1 for 402));
        insert into users values (3, substring(:s from 2 for 399));
    end^
    set term ;^
    commit;

    -- the issue's query: the first row read every byte as '.'
    select id, crypt_hash(overlay(access_mask placing ascii_char(1) from 200 for 1) using sha256)
             = crypt_hash(substring(access_mask from 1 for 199) || ascii_char(1) || substring(access_mask from 201) using sha256) as same_as_concat
    from users order by id;

    select octet_length(overlay(access_mask placing ascii_char(1) from 200 for 1)) as first_row_length,
           ascii_val(overlay(access_mask placing ascii_char(1) from 200 for 1)) as first_row_first_byte
    from users where id = 1;

    -- a binary blob as the value placed
    select crypt_hash(overlay(access_mask placing cast(x'0303' as blob sub_type binary) from 1 for 2) using sha256)
         = crypt_hash(x'0303' || substring(access_mask from 3) using sha256) as binary_placing_same
    from users where id = 1;

    -- a text blob in another character set, transliterated on the first row too
    select octet_length(overlay(cast('abcdefgh' as blob sub_type text character set utf8)
                placing cast(cast('áé' as varchar(2) character set iso8859_1) as blob sub_type text character set iso8859_1)
                from 3 for 0)) as charset_first_row_bytes
    from rdb$database;

    select cast(overlay(cast('abcdefgh' as blob sub_type text character set utf8)
                placing cast(cast('áé' as varchar(2) character set iso8859_1) as blob sub_type text character set iso8859_1)
                from 3 for 0) as varchar(20) character set utf8) as charset_first_row
    from rdb$database;
"""

act = isql_act('db', test_script, substitutions = [('[ \t]+', ' ')])

expected_stdout = """
    ID 1
    SAME_AS_CONCAT <true>
    ID 2
    SAME_AS_CONCAT <true>
    ID 3
    SAME_AS_CONCAT <true>
    FIRST_ROW_LENGTH 403
    FIRST_ROW_FIRST_BYTE 0
    BINARY_PLACING_SAME <true>
    CHARSET_FIRST_ROW_BYTES 12
    CHARSET_FIRST_ROW abáécdefgh
"""

@pytest.mark.version('>=6.0')
def test_1(act: Action):
    act.expected_stdout = expected_stdout
    act.execute(combine_output = True, charset = 'utf8')
    assert act.clean_stdout == act.clean_expected_stdout
