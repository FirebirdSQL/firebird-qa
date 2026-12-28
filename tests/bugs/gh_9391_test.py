#coding:utf-8
"""
ID:          issue-9391
ISSUE:       https://github.com/FirebirdSQL/firebird/issues/9391
TITLE:       IN list comparing INTEGER column with fractional numeric strings rounds items and returns wrong rows
DESCRIPTION:
    InListBoolNode::pass2Boolean() wrapped each list item in CastNode with castDesc = argDesc when the list and argument
    types were not index-comparable. For a text list compared against an exact numeric column this converted strings with
    the regular exact numeric cast, which rounded fractional values (e.g. '1.5' -> 2) and raised overflow for values out
    of the column range (e.g. '40000' for SMALLINT). The generic comparison used by "=" and "OR" keeps the exact value.
    Fix: for text list items against exact numeric arguments, cast to DECFLOAT(34) instead of the argument type,
    preserving the numeric value and sorting order; for INT128 arguments, where DECFLOAT(34) is not lossless, fall back
    to per-item generic comparison with FLAG_DEOPTIMIZE. Space trimming for DECFLOAT string conversion is covered by
    commit "Trim spaces when converting strings to DECFLOAT".
    The test checks IN vs OR results for fractional strings, numeric strings, SMALLINT overflow, NUMERIC scale rounding,
    BIGINT precision, INT128 high-precision values (including false-positive cases), indexed queries, and the original
    #8086 string-order case.
NOTES:
    [28.12.2026] dimitr
    Test was generated with AI assistance.
    FIX_COMMIT: https://github.com/FirebirdSQL/firebird/commit/c81806a611c925cf177331e1b7836b26e6776948
    Confirmed bug on 6.0.0.2625 before the fix.
    Checked on 6.0.0.2625 with the fix and the INT128 postfix.
    [28.12.2026] pzotov
    Checked on 6.0.0.2627-c22c04e.
"""

import pytest
from firebird.qa import *

db = db_factory()
act = python_act('db')

I128_LOW = '12345678901234567890123456789012340'
I128_HIGH = '12345678901234567890123456789012341'
F128_A = '1234567890123456789012345678.1234567890'
F128_B = '1234567890123456789012345678.1234567891'


def fetch_ids(cur, sql: str):
    cur.execute(sql)
    return [r[0] for r in cur.fetchall()]


@pytest.mark.ai
@pytest.mark.version('>=6.0')
def test_1(act: Action, capsys):

    with act.db.connect() as con:
        cur = con.cursor()

        cur.execute("""create table t9391 (
            id integer,
            n integer,
            s smallint,
            m numeric(10,2),
            b bigint,
            i128 numeric(38,0),
            f128 numeric(38,10)
        )""")
        cur.execute("create table orig8086 (id integer primary key)")
        con.commit()

        cur.execute("insert into t9391 values (1, 1, 1, 1.01, 9007199254740993, 1, 1.5)")
        cur.execute(f"insert into t9391 values (2, 2, 2, 2.00, 9007199254740992, {I128_LOW}, {F128_A})")
        cur.execute(f"insert into t9391 values (3, 3, 3, 3.00, 3, {I128_HIGH}, {F128_B})")
        for v in (1, 2, 3, 11, 12, 13):
            cur.execute("insert into orig8086 values (?)", [v])
        con.commit()

        checks = [
            ("select id from t9391 where n in ('1.5','2.5') order by id", []),
            ("select id from t9391 where n = '1.5' or n = '2.5' order by id", []),
            ("select id from t9391 where n in ('2.0','3.0') order by id", [2, 3]),
            ("select id from t9391 where s in ('40000','2') order by id", [2]),
            ("select id from t9391 where m in ('2.004','9') order by id", []),
            ("select id from t9391 where m in ('2.00','9') order by id", [2]),
            ("select id from t9391 where b in ('9007199254740992') order by id", [2]),
            (f"select id from t9391 where i128 in ('{I128_HIGH}','999') order by id", [3]),
            (f"select id from t9391 where i128 in ('{I128_LOW}','999') order by id", [2]),
            (f"select id from t9391 where f128 in ('{F128_A}','9') order by id", [2]),
            (f"select id from t9391 where f128 in ('{F128_B}','9') order by id", [3]),
            ("select id from orig8086 where id in ('2','12') order by id", [2, 12]),
            ("select id from orig8086 where id in ('02','12') order by id", [2, 12]),
        ]

        for sql, expected in checks:
            got = fetch_ids(cur, sql)
            assert got == expected, f'{sql}: got {got}, expected {expected}'

        cur.execute("create index ix_t9391_n on t9391 (n)")
        cur.execute("create index ix_t9391_i128 on t9391 (i128)")
        cur.execute("create index ix_t9391_f128 on t9391 (f128)")
        con.commit()

        indexed_checks = [
            ("select id from t9391 where n in ('1.5','2.5') order by id", []),
            ("select id from t9391 where n in ('2.0','3.0') order by id", [2, 3]),
            (f"select id from t9391 where i128 in ('{I128_HIGH}','999') order by id", [3]),
            (f"select id from t9391 where i128 in ('{I128_LOW}','999') order by id", [2]),
            (f"select id from t9391 where f128 in ('{F128_A}','9') order by id", [2]),
            (f"select id from t9391 where f128 in ('{F128_B}','9') order by id", [3]),
        ]

        for sql, expected in indexed_checks:
            got = fetch_ids(cur, sql)
            assert got == expected, f'indexed: {sql}: got {got}, expected {expected}'
