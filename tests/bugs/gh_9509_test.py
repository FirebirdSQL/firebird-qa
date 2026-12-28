#coding:utf-8
"""
ID:          issue-9509
ISSUE:       https://github.com/FirebirdSQL/firebird/issues/9509
TITLE:       IN list with numeric items of different scales can raise "numeric value is out of range"
DESCRIPTION:
    DataTypeUtilBase::makeFromList() derived a common exact numeric type for IN list items by taking the maximum storage
    type, maximum length and minimum scale, but did not widen the storage when the combined integer digits plus scale
    exceeded the selected type capacity. For example, combining INTEGER (LONG) with NUMERIC(9,4) produced LONG with
    scale -4 (max 214748.3647), so items like 214749 overflowed; combining literals 1000 and 0.0000000000000001 produced
    BIGINT with scale -16, which cannot hold 1000. The equivalent OR expression evaluates each comparison separately and
    works. Fix: compute the integer digit capacity of each exact numeric operand, add the required fractional digits and
    promote SHORT -> LONG -> INT64 -> INT128 as needed.
    The test checks the original DOUBLE PRECISION and table-column cases from the issue, boundary values around the
    previous overflow limits, and parity with the equivalent OR predicates.
NOTES:
    [28.12.2026] dimitr
    Test was generated with AI assistance.
    Confirmed bug on 6.0.0.2625 before the fix: "f in (1000, 0.0000000000000001)" and "214749 in (i, n94)" raised
    SQLSTATE 22003 numeric value out of range, while the equivalent OR queries returned 1. Checked on 6.0.0.2625 with the fix.
    [28.12.2026] pzotov
    Checked on 6.0.0.2627-c22c04e.
"""

import pytest
from firebird.qa import *

db = db_factory()
act = python_act('db')


@pytest.mark.ai
@pytest.mark.version('>=6.0')
def test_1(act: Action, capsys):

    with act.db.connect() as con:
        cur = con.cursor()

        cur.execute("create table t9509 (f double precision)")
        cur.execute("""create table t9509_num (
            i integer,
            s smallint,
            b bigint,
            n94 numeric(9,4),
            n42 numeric(4,2),
            n1810 numeric(18,10)
        )""")
        con.commit()

        cur.execute("insert into t9509 values (1000)")
        cur.execute("insert into t9509_num values (214749, 328, 922337204, 1.5, 1.5, 1.5)")
        con.commit()

        checks = [
            ("select count(*) from t9509 where f = 1000 or f = 0.0000000000000001", 1),
            ("select count(*) from t9509 where f in (1000, 0.0000000000000001)", 1),
            ("select count(*) from t9509_num where 214749 in (i, n94)", 1),
            ("select count(*) from t9509_num where 214749 = i or 214749 = n94", 1),
            ("select count(*) from t9509_num where 328 in (s, n42)", 1),
            ("select count(*) from t9509_num where 328 = s or 328 = n42", 1),
            ("select count(*) from t9509_num where 922337204 in (b, n1810)", 1),
            ("select count(*) from t9509_num where 922337204 = b or 922337204 = n1810", 1),
            ("select count(*) from t9509_num where 5 in (i, n94)", 0),
            ("select count(*) from t9509_num where 5 = i or 5 = n94", 0),
            ("select count(*) from t9509_num where 214748 in (i, n94)", 0),
            ("select count(*) from t9509_num where 327 in (s, n42)", 0),
            ("select count(*) from t9509_num where 922337203 in (b, n1810)", 0),
        ]

        for sql, expected in checks:
            cur.execute(sql)
            got = cur.fetchone()[0]
            assert got == expected, f'{sql}: got {got}, expected {expected}'
