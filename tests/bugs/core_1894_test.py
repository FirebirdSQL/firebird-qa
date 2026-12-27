#coding:utf-8

"""
ID:          issue-2325
ISSUE:       https://github.com/FirebirdSQL/firebird/issues/2325
TITLE:       Circular dependencies between computed fields crash the engine
DESCRIPTION:
    The test creates two tables whose computed fields form a circle, then it alters a computed field to reference another
    computed field of the same circle and drops a column that another computed field references. Every such statement must be
    refused with a clean error (see NOTES and expected output). On a build with the bug the circle was detected too late and
    the subsequent 'select' could crash the server (checked on WI-T4.0.0.399).
NOTES:
    [05.03.2026] pzotov
        Adjusted expected output (changed since #b38046e1, 'Encapsulation of metadata cache'; 24.02.26 17:31 +0000).
        Checked on 6.0.0.1807-46797ab.
    [12.04.2026] pzotov
        Adjusted expected output which has changed since 6.0.0.1808 2026.03.06 0acd6e02
        ('Avoid adding new dependencies to database too early')
        Checked on 6.0.0.1891-f2367d8.
    [19.11.2026] pzotov
        Adjusted expected output which has changed since commit 880e1abb
        ('Fixed regression when check dependencies of computed fields').
        Now the check for circular dependencies of computed fields runs on phase 5 of
        DDL processing, i.e. AFTER dependencies are stored (and it also traverses
        transaction->tra_dependencies). Because of this:
            * 'alter table t alter n1 computed by (n2)' now IMMEDIATELY raises
              "Cannot have circular dependencies with computed fields" whereas before
              this statement silently succeeded and the circle was detected only later,
              during commit of deferred work (see test_880e1abb.py which checks this
              scenario in isolated way);
            * COMMIT no longer raises this error.
        Checked on:
            * 6.0.0.2483-8ecd851 -- old output, expected_stdout_6x_prev (kept for reference);
            * 6.0.0.2488-6158583 -- new output, expected_stdout_6x.
        Checked on: 5.0.5.2013; 4.0.8.3352; 3.0.15.33893
"""

import pytest
from firebird.qa import *

db = db_factory()

test_script = """
    recreate table t (
        n integer,
        n1 computed by (n),
        n2 computed by (n1)
    );

    recreate table t2 (
        n integer,
        c1 computed by (1),
        c2 computed by (c1)
    );

    alter table t alter n1 computed by (n2);
    commit;

    set autoddl off;
    alter table t2 drop c1;
    alter table t2 add c1 computed by (c2);
    commit;

    select * from t;
    select * from t2; -- THIS LEAD SERVER CRASH (checked on WI-T4.0.0.399)
"""

substitutions = [('BLR at offset \\d+', 'BLR at offset N')]
act = isql_act('db', test_script, substitutions = substitutions)

expected_stdout_5x = """
    Statement failed, SQLSTATE = 42000
    unsuccessful metadata update
    -Cannot have circular dependencies with computed fields

    Statement failed, SQLSTATE = 42000
    unsuccessful metadata update
    -cannot delete
    -COLUMN T2.C1
    -there are 1 dependencies

    Statement failed, SQLSTATE = 42000
    Cannot have circular dependencies with computed fields

    Statement failed, SQLSTATE = 42000
    unsuccessful metadata update
    -cannot delete
    -COLUMN T2.C1
    -there are 1 dependencies
"""

expected_stdout_6x = """
    Statement failed, SQLSTATE = 42000
    unsuccessful metadata update
    -Cannot have circular dependencies with computed fields

    Statement failed, SQLSTATE = 42S22
    unsuccessful metadata update
    -ALTER TABLE "PUBLIC"."T2" failed
    -invalid request BLR at offset 5
    -column "C1" is not defined in table "PUBLIC"."T2"

    Statement failed, SQLSTATE = 42000
    unsuccessful metadata update
    -cannot delete
    -COLUMN "PUBLIC"."T2"."C1"
    -there are 1 dependencies

    Statement failed, SQLSTATE = 42S22
    invalid request BLR at offset 5
    -column "C1" is not defined in table "PUBLIC"."T2"

    Statement failed, SQLSTATE = 42000
    unsuccessful metadata update
    -cannot delete
    -COLUMN "PUBLIC"."T2"."C1"
    -there are 1 dependencies
"""

# Output for builds that do NOT contain commit 880e1abb ('Fixed regression when
# check dependencies of computed fields'): there the ALTER of computed field to
# reference another computed field silently succeeded, and the circular dependency
# was detected only during commit of the deferred work:
expected_stdout_6x_prev = """
    Statement failed, SQLSTATE = 42S22
    unsuccessful metadata update
    -ALTER TABLE "PUBLIC"."T2" failed
    -invalid request BLR at offset 5
    -column "C1" is not defined in table "PUBLIC"."T2"

    Statement failed, SQLSTATE = 42000
    unsuccessful metadata update
    -cannot delete
    -COLUMN "PUBLIC"."T2"."C1"
    -there are 1 dependencies

    Statement failed, SQLSTATE = 42000
    Cannot have circular dependencies with computed fields

    Statement failed, SQLSTATE = 42S22
    invalid request BLR at offset 5
    -column "C1" is not defined in table "PUBLIC"."T2"

    Statement failed, SQLSTATE = 42000
    unsuccessful metadata update
    -cannot delete
    -COLUMN "PUBLIC"."T2"."C1"
    -there are 1 dependencies
"""

@pytest.mark.version('>=3.0.2')
def test_1(act: Action):
    if act.is_version('<6'):
        act.expected_stdout = expected_stdout_5x
    else:
        # Since commit 880e1abb the circular dependency is detected on the ALTER
        # statement itself; build 6.0.0.2483-8ecd851 (without the commit) still
        # produces the old output, see expected_stdout_6x_prev.
        act.expected_stdout = expected_stdout_6x
    act.execute(combine_output = True)
    assert act.clean_stdout == act.clean_expected_stdout
