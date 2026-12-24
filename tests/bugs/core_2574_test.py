#coding:utf-8

"""
ID:          issue-2984
ISSUE:       https://github.com/FirebirdSQL/firebird/issues/2984
JIRA:        CORE-2574
TITLE:       Silly FK attempt asserts in the DEV_BUILD and gives wrong error in RELEASE.
DESCRIPTION:
    The report's two statements, as SYSDBA: a foreign key from the monitoring table MON$STATEMENTS to a user
    table. A debug build lost the connection on an assert; a release build said 'persistent table
    "MON$STATEMENTS" cannot reference persistent table "T"', treating a virtual table as persistent.
    Now the ALTER must be refused up front as a change to a system table, no constraint may be stored,
    and the connection must stay usable.
NOTES:
    Fixed in 3.0.0 by 1a9830ebd6 ("Do not let SYSDBA modify structure of system tables"): the ALTER is refused
    before the foreign key code runs. 6.0 words the refusal differently (MON$ tables live in the SYSTEM schema),
    hence expected_stdout_5x / expected_stdout_6x.
    The test connects as SYSDBA (the act user), as the report did - a non-privileged user would be refused anyway.
    Confirmed bug on 2.5.9.27139 (release build): 'persistent table "MON$STATEMENTS" cannot reference
    persistent table "T"'.
    Checked on 6.0.0.2550-427c899 (master), 5.0.4.1812, 4.0.7.3271, 3.0.14.33856.
"""

import pytest
from firebird.qa import *

db = db_factory()

test_script = """
    set list on;
    create table t(a int primary key);
    commit;
    alter table mon$statements add constraint z foreign key(mon$statement_id) references t(a);
    commit;
    select count(*) as fk_count from rdb$relation_constraints where rdb$constraint_name = 'Z';
"""

act = isql_act('db', test_script, substitutions = [('[ \t]+', ' ')])

expected_stdout_5x = """
    Statement failed, SQLSTATE = 28000
    unsuccessful metadata update
    -ALTER TABLE MON$STATEMENTS failed
    -no permission for ALTER access to TABLE MON$STATEMENTS
    FK_COUNT 0
"""

expected_stdout_6x = """
    Statement failed, SQLSTATE = 28000
    ALTER TABLE "SYSTEM"."MON$STATEMENTS" failed
    -Cannot CREATE/ALTER/DROP TABLE in SYSTEM schema
    FK_COUNT 0
"""

@pytest.mark.version('>=3.0')
def test_1(act: Action):
    assert act.db.user.upper() == 'SYSDBA', 'The report is about SYSDBA; run as SYSDBA'
    act.expected_stdout = expected_stdout_5x if act.is_version('<6') else expected_stdout_6x
    act.execute(combine_output = True)
    assert act.clean_stdout == act.clean_expected_stdout
