#coding:utf-8

"""
ID:          issue-582
ISSUE:       https://github.com/FirebirdSQL/firebird/issues/582
TITLE:       Params and fieldlength?
DESCRIPTION:
    A VARCHAR(10) column is compared with a parameter longer than 10 characters, using '=', LIKE and
    CONTAINING. The client sends the value as a VARCHAR of its own length (13 or 14 characters).
    The engine used to copy each parameter into its own VARCHAR(10) descriptor and raised
    "string right truncation, expected length 10, actual 13" (SQLCODE -303, the reporter's error).
    Now the comparison runs on the value as sent: no error, and no row matches.
JIRA:        CORE-251
NOTES:
    python_act, because isql can't send parameter values. firebird-driver sends a str parameter as
    a VARCHAR of the value's length, which is what this test needs - the client sends a wider value
    than the server described. (A client that keeps the described VARCHAR(10) can't send 13 bytes at
    all; CAST(? AS VARCHAR(n)) stays the way to do that.)
    The engine's own EXECUTE STATEMENT path is not covered here: in PSQL,
    execute statement ('... where name = ?') ('a_bigger_name') still raises "expected length 10,
    actual 13" on 6.0.0.2550, as it does on 5.0.4.
    Confirmed bug on 5.0.4.1812: all three long-parameter queries fail with SQLCODE -303,
    "string right truncation, expected length 10, actual 13" (14 for LIKE).
    Fixed by 11d5d59243 ("Fix for #8082 by making engine to use user buffers directly (#8145)", 6.0),
    which removed mapInOut(). Not backported to 5.x.
    Checked on 6.0.0.2550-427c899009.
"""

import pytest
from firebird.qa import *
from firebird.driver import DatabaseError

init_script = """
    create table atable(name varchar(10));
    insert into atable(name) values('a_big_name');
    commit;
"""

db = db_factory(init = init_script)

act = python_act('db')

CHECKS = (
    ('select count(*) from atable where name = ?', 'a_big_name'),
    ('select count(*) from atable where name = ?', 'a_bigger_name'),
    ('select count(*) from atable where name like ?', 'a_bigger_name%'),
    ('select count(*) from atable where name containing ?', 'a_bigger_name'),
)

expected_stdout = """
    select count(*) from atable where name = ? / a_big_name: 1
    select count(*) from atable where name = ? / a_bigger_name: 0
    select count(*) from atable where name like ? / a_bigger_name%: 0
    select count(*) from atable where name containing ? / a_bigger_name: 0
"""

@pytest.mark.version('>=6.0')
def test_1(act: Action, capsys):
    with act.db.connect() as con:
        cur = con.cursor()
        for sql, value in CHECKS:
            try:
                cur.execute(sql, [value])
                print(f'{sql} / {value}: {cur.fetchone()[0]}')
            except DatabaseError as e:
                print(f'{sql} / {value}: error {e.sqlcode}')
                print(e.__str__())

    act.expected_stdout = expected_stdout
    act.stdout = capsys.readouterr().out
    assert act.clean_stdout == act.clean_expected_stdout
