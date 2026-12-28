#coding:utf-8

"""
ID:          issue-2288
ISSUE:       https://github.com/FirebirdSQL/firebird/issues/2288
TITLE:       Trivial error message issue when dropping table (more?) with quotes or zero-length identifiers (CORE-1858)
DESCRIPTION:
    Two complaints in one report.
    `DROP TABLE ""` said "Table  does not exist" while `CREATE TABLE ""` refused the empty name.
    The "does not exist" messages printed names unquoted and unescaped, so "oli vier" and "o""malley"
    came back as oli vier and o"malley.
    Test drops a table, a view and a procedure named "" - each must stop in the parser with
    "Zero length identifiers are not allowed" - then drops "oli vier" (table, view, procedure) and "o""malley",
    which don't exist, and checks how the names are printed. A last select checks the connection is still usable.
NOTES:
    [07.12.2026] andrevanzuydam
        The empty name is refused since 3.0.0 (3b8491a0bf, "Reject zero length identifiers in the scanner").
        The quoting is fixed in 6.0 only (cea9f33e96, "Feature #1113 - Add support for SQL Schemas": the names
        go through toQuotedString), so 3.x-5.x still print them unquoted - expected_stdout_5x pins that, and
        expected_stdout_6x pins the quoted, schema-qualified names.
        Confirmed bug on 2.5.9.27139: "Table  does not exist", "View  does not exist", "Procedure  not found",
        and "Table o"malley does not exist". Unquoted names also on 3.0.14.33856 and 5.0.4.1812.
    [28.12.2026] pzotov
        Checked on 6.0.0.2626-1e3faa8; 5.0.5.2084-e26b265; 4.0.8.3400-572294c; 3.0.15.33940-33ddb0c
"""

import pytest
from firebird.qa import *

db = db_factory()

test_script = """
    set list on;
    drop table "";
    drop view "";
    drop procedure "";
    drop table "oli vier";
    drop table "o""malley";
    drop view "oli vier";
    drop procedure "oli vier";
    select 'alive' as conn from rdb$database;
"""

# 4.0+ adds the position of the empty identifier; 3.0 doesn't.
act = isql_act('db', test_script, substitutions = [('^-At line.*', ''), ('[ \t]+', ' ')])

expected_stdout_5x = """
    Statement failed, SQLSTATE = 42000
    Dynamic SQL Error
    -SQL error code = -104
    -Zero length identifiers are not allowed
    Statement failed, SQLSTATE = 42000
    Dynamic SQL Error
    -SQL error code = -104
    -Zero length identifiers are not allowed
    Statement failed, SQLSTATE = 42000
    Dynamic SQL Error
    -SQL error code = -104
    -Zero length identifiers are not allowed
    Statement failed, SQLSTATE = 42S02
    unsuccessful metadata update
    -DROP TABLE oli vier failed
    -SQL error code = -607
    -Invalid command
    -Table oli vier does not exist
    Statement failed, SQLSTATE = 42S02
    unsuccessful metadata update
    -DROP TABLE o"malley failed
    -SQL error code = -607
    -Invalid command
    -Table o"malley does not exist
    Statement failed, SQLSTATE = 42S02
    unsuccessful metadata update
    -DROP VIEW oli vier failed
    -SQL error code = -607
    -Invalid command
    -View oli vier does not exist
    Statement failed, SQLSTATE = 42000
    unsuccessful metadata update
    -DROP PROCEDURE oli vier failed
    -Procedure oli vier not found
    CONN alive
"""

expected_stdout_6x = """
    Statement failed, SQLSTATE = 42000
    Dynamic SQL Error
    -SQL error code = -104
    -Zero length identifiers are not allowed
    Statement failed, SQLSTATE = 42000
    Dynamic SQL Error
    -SQL error code = -104
    -Zero length identifiers are not allowed
    Statement failed, SQLSTATE = 42000
    Dynamic SQL Error
    -SQL error code = -104
    -Zero length identifiers are not allowed
    Statement failed, SQLSTATE = 42S02
    unsuccessful metadata update
    -DROP TABLE "PUBLIC"."oli vier" failed
    -SQL error code = -607
    -Invalid command
    -Table "PUBLIC"."oli vier" does not exist
    Statement failed, SQLSTATE = 42S02
    unsuccessful metadata update
    -DROP TABLE "PUBLIC"."o""malley" failed
    -SQL error code = -607
    -Invalid command
    -Table "PUBLIC"."o""malley" does not exist
    Statement failed, SQLSTATE = 42S02
    unsuccessful metadata update
    -DROP VIEW "PUBLIC"."oli vier" failed
    -SQL error code = -607
    -Invalid command
    -View "PUBLIC"."oli vier" does not exist
    Statement failed, SQLSTATE = 42000
    unsuccessful metadata update
    -DROP PROCEDURE "PUBLIC"."oli vier" failed
    -Procedure "PUBLIC"."oli vier" not found
    CONN alive
"""

@pytest.mark.version('>=3.0')
def test_1(act: Action):
    act.expected_stdout = expected_stdout_5x if act.is_version('<6') else expected_stdout_6x
    act.execute(combine_output = True)
    assert act.clean_stdout == act.clean_expected_stdout
