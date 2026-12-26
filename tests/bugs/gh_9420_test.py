#coding:utf-8

"""
ID:          issue-9420
ISSUE:       https://github.com/FirebirdSQL/firebird/issues/9420
TITLE:       Expression index keys depend on the session's time zone and DECFLOAT rounding
DESCRIPTION:
    An index key is computed in the session that stores the row and looked up in the session that
    reads it, so an expression or condition that depends on the session (its time zone, its DECFLOAT
    rounding, the current date) stores different keys for the same value and a query through the
    index misses rows. CREATE INDEX now refuses such an expression or condition.
    Test checks five refused shapes - a cast from a type with a time zone, the same cast behind a
    COMPUTED BY column, a DECFLOAT cast that rounds, CURRENT_DATE in a partial index (issue 9355) and
    the time zone of a value without one - two that stay allowed, and an ALTER COLUMN TYPE refused
    because it would rebuild an allowed index on a DECFLOAT.
NOTES:
    Before the fix, a second attachment at +02:00 (or rounding DECFLOAT down) made the index return
    1 row where a natural scan returned 2; confirmed on 4.0.7.3271, 5.0.4.1812 and 6.0.0.2550-427c899.
    Checked on 6.0.0.2550: 427c899 with the fix (fix/session-dependent-index-keys ea92b163) applied.
"""

import pytest
from firebird.qa import *

db = db_factory()

test_script = """
    set list on;
    create table t (id integer, ts timestamp with time zone, lts timestamp, v decfloat(16), due date,
        n integer, ts_local computed by (cast(ts as timestamp)));
    commit;

    create index t_local on t computed by (cast(ts as timestamp));
    create index t_comp on t computed by (ts_local);
    create index d_int on t computed by (cast(v as integer));
    create index t_due on t (due) where due <= current_date;
    create index l_zone on t computed by (extract(timezone_hour from lts));

    create index t_hour on t computed by (extract(hour from ts));
    create index d_trunc on t computed by (trunc(v));
    create index n_third on t computed by (n / 3);
    commit;

    alter table t alter n type decfloat(16);
    commit;

    select trim(rdb$index_name) as created from rdb$indices where rdb$relation_name = 'T' order by 1;
"""

act = isql_act('db', test_script, substitutions = [('[ \t]+', ' ')])

expected_stdout = """
    Statement failed, SQLSTATE = 42000
    unsuccessful metadata update
    -CREATE INDEX "PUBLIC"."T_LOCAL" failed
    -Expression or condition of index "PUBLIC"."T_LOCAL" depends on the session (SET TIME ZONE)
    Statement failed, SQLSTATE = 42000
    unsuccessful metadata update
    -CREATE INDEX "PUBLIC"."T_COMP" failed
    -Expression or condition of index "PUBLIC"."T_COMP" depends on the session (SET TIME ZONE)
    Statement failed, SQLSTATE = 42000
    unsuccessful metadata update
    -CREATE INDEX "PUBLIC"."D_INT" failed
    -Expression or condition of index "PUBLIC"."D_INT" depends on the session (SET DECFLOAT ROUND)
    Statement failed, SQLSTATE = 42000
    unsuccessful metadata update
    -CREATE INDEX "PUBLIC"."T_DUE" failed
    -Expression or condition of index "PUBLIC"."T_DUE" depends on the session (CURRENT_DATE)
    Statement failed, SQLSTATE = 42000
    unsuccessful metadata update
    -CREATE INDEX "PUBLIC"."L_ZONE" failed
    -Expression or condition of index "PUBLIC"."L_ZONE" depends on the session (SET TIME ZONE)
    Statement failed, SQLSTATE = 42000
    unsuccessful metadata update
    -ALTER TABLE "PUBLIC"."T" failed
    -Expression or condition of index "PUBLIC"."N_THIRD" depends on the session (SET DECFLOAT ROUND)
    CREATED D_TRUNC
    CREATED N_THIRD
    CREATED T_HOUR
"""

@pytest.mark.version('>=6.0')
def test_1(act: Action):
    act.expected_stdout = expected_stdout
    act.execute(combine_output = True)
    assert act.clean_stdout == act.clean_expected_stdout
