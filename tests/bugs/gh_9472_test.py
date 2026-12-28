#coding:utf-8

"""
ID:          issue-9472
ISSUE:       https://github.com/FirebirdSQL/firebird/issues/9472
TITLE:       TYPE clause after another clause on the same column loses the column's character set
DESCRIPTION:
    In a UTF8 database a column with no character set of its own uses UTF8. When one ALTER TABLE
    statement has another clause on the column before ALTER ... TYPE, the TYPE clause stores the
    column with character set NONE (3.0 - 5.0), or 6.0 refuses it with "New size specified for
    column ... must be at least 4 characters". A TYPE clause on its own keeps UTF8.
    Test widens such a column after SET DEFAULT, then checks the character set and stores 'éé'.
NOTES:
    Confirmed on 3.0.14, 4.0.7 and 5.0.4 (character set becomes NONE, the INSERT fails) and on
    6.0.0.2575-b84db08316 (the ALTER fails).
    Fixed for 6.0 by PR 9479 and for 5.0 by PR 9480; 3.0 and 4.0 keep the bug, so the test starts at 5.0.
    The >=5.0 marker holds only if PR 9480 is taken for 5.0; if only the 6.0 fix goes in, it becomes >=6.0.
"""

import pytest
from firebird.qa import *

db = db_factory(charset = 'utf8')

test_script = """
    set list on;
    create table test (id int, v varchar(1));
    commit;
    alter table test alter v set default 'x', alter v type varchar(2);
    commit;
    select c.rdb$character_set_name as cs_name
    from rdb$relation_fields r
    join rdb$fields f on f.rdb$field_name = r.rdb$field_source
    join rdb$character_sets c on c.rdb$character_set_id = f.rdb$character_set_id
    where r.rdb$relation_name = upper('test') and r.rdb$field_name = upper('v');
    insert into test (id, v) values (1, 'éé');
    select id, v from test;
"""

act = isql_act('db', test_script, substitutions = [('[ \t]+', ' ')])

expected_stdout = """
    CS_NAME UTF8
    ID 1
    V éé
"""

@pytest.mark.version('>=5.0')
def test_1(act: Action):
    act.expected_stdout = expected_stdout
    act.execute(combine_output = True)
    assert act.clean_stdout == act.clean_expected_stdout
