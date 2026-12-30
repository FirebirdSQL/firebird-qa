#coding:utf-8

"""
ID:          functional.dsql.grouping_sets
ISSUE:       5283
TITLE:       GROUPING SETS, ROLLUP, CUBE, GROUPING_ID, window functions and ORDER BY regressions
DESCRIPTION:
  Covers GROUPING SETS, ROLLUP and CUBE as implemented in FirebirdSQL/firebird#9029.
  See also https://github.com/FirebirdSQL/firebird/issues/1016.

  The test data intentionally contains:
    * several normal dimension values,
    * real NULL values in grouping columns,
    * two fiscal years to verify WHERE filtering before aggregation,
    * totals where positional ORDER BY can detect leaked hidden grouping columns,
    * a second table dedicated to mixed grouping items such as
      GROUP BY a, ROLLUP(b, c), CUBE(e, f).

  The positional ORDER BY assertions are regression checks. They are intended to
  catch bugs where internally added hidden grouping columns are incorrectly counted
  as visible select-list columns, e.g. ORDER BY 1 sorting by a hidden column instead
  of the first expression specified by the user.

  The mixed grouping and GROUPING_ID assertions verify the expansion of independent
  grouping items and the bit order of GROUPING_ID(). The window-function assertion
  verifies that grouped rows can be consumed by analytic/window functions without
  hidden grouping columns leaking into the visible result shape or sort positions.
  PSQL assertions cover stored procedures, triggers and EXECUTE BLOCK.
  Native aggregation tests compare results and metadata with ordinary GROUP BY
  queries. They cover repeated sets, filtered DISTINCT aggregates, cursor reuse,
  index order, large groups and correlated subqueries in nested sort expressions.
  Additional checks cover nested grouping scopes, forced plans, duplicate masks,
  floating-point subtotals and custom aggregate cleanup after errors.
  Output metadata checks distinguish field names from aliases for computed
  grouping keys and shared GROUPING and GROUPING_ID expressions.
NOTES:
  Checked on Firebird 6.0.0.2627 (9758b81ed8), Windows x64 Release, SuperServer.
"""

import re
from collections import Counter
from decimal import Decimal
from itertools import combinations, cycle, islice

import pytest
from firebird.driver import DatabaseError
from firebird.qa import *


init_script = """
    create table gs_sales (
        id integer not null primary key,
        region varchar(10),
        dept varchar(10),
        product varchar(10),
        fiscal_year integer not null,
        qty integer not null,
        amount integer not null
    );

    insert into gs_sales values (1,  'NORTH', 'HARDWARE', 'HAMMER', 2024, 2, 20);
    insert into gs_sales values (2,  'NORTH', 'HARDWARE', 'SAW',    2024, 1, 15);
    insert into gs_sales values (3,  'NORTH', 'SOFTWARE', 'IDE',    2024, 3, 60);
    insert into gs_sales values (4,  'SOUTH', 'HARDWARE', 'HAMMER', 2024, 4, 40);
    insert into gs_sales values (5,  'SOUTH', 'SOFTWARE', 'IDE',    2024, 2, 50);
    insert into gs_sales values (6,  'SOUTH', 'SOFTWARE', 'IDE',    2025, 1, 30);
    insert into gs_sales values (7,  'EAST',  'HARDWARE', 'SAW',    2024, 5, 25);
    insert into gs_sales values (8,  'EAST',  null,       'HAMMER', 2024, 1, 10);
    insert into gs_sales values (9,  null,    'HARDWARE', 'HAMMER', 2024, 1, 12);
    insert into gs_sales values (10, 'NORTH', 'HARDWARE', 'HAMMER', 2025, 1, 22);

    create table gs_mix_sales (
        id integer not null primary key,
        a varchar(10) not null,
        b varchar(10) not null,
        c varchar(10) not null,
        e varchar(10) not null,
        f varchar(10) not null,
        amount integer not null
    );

    insert into gs_mix_sales values (1, 'A', 'B1', 'C1', 'E1', 'F1', 10);
    insert into gs_mix_sales values (2, 'A', 'B1', 'C2', 'E1', 'F2', 20);
    insert into gs_mix_sales values (3, 'A', 'B2', 'C1', 'E2', 'F1', 30);
    insert into gs_mix_sales values (4, 'Z', 'B1', 'C1', 'E1', 'F1', 40);

    create table gs_regression_sales (
        id integer not null primary key,
        region varchar(10),
        dept varchar(10),
        product varchar(10),
        sold_at date not null,
        amount integer not null
    );

    insert into gs_regression_sales values (1, 'NORTH', 'HARDWARE', 'HAMMER', date '2024-01-10', 20);
    insert into gs_regression_sales values (2, 'NORTH', 'HARDWARE', 'SAW',    date '2024-01-11', 15);
    insert into gs_regression_sales values (3, 'NORTH', 'SOFTWARE', 'IDE',    date '2024-02-01', 60);
    insert into gs_regression_sales values (4, 'SOUTH', 'HARDWARE', 'HAMMER', date '2024-02-05', 40);
    insert into gs_regression_sales values (5, 'SOUTH', 'SOFTWARE', 'IDE',    date '2025-03-01', 30);
    insert into gs_regression_sales values (6, 'EAST',  'HARDWARE', 'SAW',    date '2025-03-03', 25);

    create table gs_invalid_sales (
        id integer not null primary key,
        region varchar(10),
        dept varchar(10),
        product varchar(10),
        amount integer not null
    );

    insert into gs_invalid_sales values (1, 'NORTH', 'HARDWARE', 'HAMMER', 20);
    insert into gs_invalid_sales values (2, 'NORTH', 'HARDWARE', 'SAW',    15);
    insert into gs_invalid_sales values (3, 'NORTH', 'SOFTWARE', 'IDE',    60);
    insert into gs_invalid_sales values (4, 'SOUTH', 'HARDWARE', 'HAMMER', 40);
    insert into gs_invalid_sales values (5, 'SOUTH', 'SOFTWARE', 'IDE',    50);

    create table gs_no_gid_sales (
        id integer not null primary key,
        region varchar(10),
        dept varchar(10),
        sold_at date not null,
        amount integer not null
    );

    insert into gs_no_gid_sales values (1, 'NORTH', 'HARDWARE', date '2024-01-10', 20);
    insert into gs_no_gid_sales values (2, 'NORTH', 'HARDWARE', date '2024-01-11', 15);
    insert into gs_no_gid_sales values (3, 'NORTH', 'SOFTWARE', date '2024-02-01', 60);
    insert into gs_no_gid_sales values (4, 'SOUTH', 'HARDWARE', date '2024-02-05', 40);
    insert into gs_no_gid_sales values (5, 'SOUTH', 'SOFTWARE', date '2025-03-01', 30);
    insert into gs_no_gid_sales values (6, 'EAST',  'HARDWARE', date '2025-03-03', 25);

    create table gs_no_gid_mix_sales (
        id integer not null primary key,
        a varchar(10) not null,
        b varchar(10) not null,
        c varchar(10) not null,
        e varchar(10) not null,
        f varchar(10) not null,
        amount integer not null
    );

    insert into gs_no_gid_mix_sales values (1, 'A', 'B1', 'C1', 'E1', 'F1', 10);
    insert into gs_no_gid_mix_sales values (2, 'A', 'B1', 'C2', 'E1', 'F2', 20);
    insert into gs_no_gid_mix_sales values (3, 'A', 'B2', 'C1', 'E2', 'F1', 30);
    insert into gs_no_gid_mix_sales values (4, 'Z', 'B1', 'C1', 'E1', 'F1', 40);

    create table gs_psql_trigger_log (
        id integer not null primary key,
        amount_sum integer
    );

    commit;
"""

# Python copy of GS_MIX_SALES, used to derive the expected result for mixed
# grouping items. Keeping this separate from the SQL query avoids hard-coding a
# very long expected list while still making the intended GROUP BY expansion clear.
MIX_ROWS = [
    ('A', 'B1', 'C1', 'E1', 'F1', 10),
    ('A', 'B1', 'C2', 'E1', 'F2', 20),
    ('A', 'B2', 'C1', 'E2', 'F1', 30),
    ('Z', 'B1', 'C1', 'E1', 'F1', 40),
]


db = db_factory(init=init_script)
act = python_act('db')


def _normalize_value(value):
    if isinstance(value, Decimal) and value == value.to_integral_value():
        return int(value)
    return value


def _fetch_rows(act, sql):
    with act.db.connect() as con:
        cur = con.cursor()
        cur.execute(sql)
        return [tuple(_normalize_value(value) for value in row) for row in cur.fetchall()]


def _assert_rows(act, label, sql, expected):
    actual = _fetch_rows(act, sql)
    assert actual == expected, (
        f"\n{label}\n"
        f"Expected:\n{expected!r}\n"
        f"Actual:\n{actual!r}\n"
    )


def _assert_sql_fails(act, sql, expected_gdscode, *, valid_group_by=None, expected_detail=None):
    """Check that the statement fails at prepare time for the expected reason."""
    with act.db.connect() as con:
        cur = con.cursor()
        if valid_group_by:
            # An engine without the extension can also report an unknown token.
            cur.prepare(f'select count(*) from gs_invalid_sales group by {valid_group_by}').free()

        with pytest.raises(DatabaseError) as exc_info:
            cur.prepare(sql)

    error = exc_info.value
    assert error.sqlcode == -104, str(error)
    assert error.sqlstate == '42000', str(error)
    assert expected_gdscode in error.gds_codes, str(error)
    if expected_detail:
        assert expected_detail in str(error)


def _grouping_id(*flags):
    """GROUPING_ID bit order: first argument is the most significant bit."""
    value = 0
    for flag in flags:
        value = value * 2 + flag
    return value


def _nulls_first(value):
    return (value is not None, value)


def _expected_mixed_grouping_rows():
    # GROUP BY a, ROLLUP(b, c), CUBE(e, f) expands to:
    #   a is always grouped normally,
    #   rollup(b, c) -> (b, c), (b), (),
    #   cube(e, f)   -> (e, f), (e), (f), ().
    rollup_bc_flags = [
        (0, 0),
        (0, 1),
        (1, 1),
    ]
    cube_ef_flags = [
        (0, 0),
        (0, 1),
        (1, 0),
        (1, 1),
    ]

    expected = []
    for gb, gc in rollup_bc_flags:
        for ge, gf in cube_ef_flags:
            flags = (0, gb, gc, ge, gf)
            groups = {}
            for a, b, c, e, f, amount in MIX_ROWS:
                key = (
                    a,
                    None if gb else b,
                    None if gc else c,
                    None if ge else e,
                    None if gf else f,
                )
                groups.setdefault(key, [0, 0])
                groups[key][0] += amount
                groups[key][1] += 1

            gid = _grouping_id(*flags)
            for key, (amount_sum, row_counts) in groups.items():
                expected.append((gid, *flags, *key, amount_sum, row_counts))

    expected.sort(
        key=lambda row: (
            row[6],      # a
            row[0],      # grouping_id(a, b, c, e, f)
            _nulls_first(row[7]),
            _nulls_first(row[8]),
            _nulls_first(row[9]),
            _nulls_first(row[10]),
        )
    )
    return expected


def _expected_mixed_grouping_rows_without_grouping_id():
    rollup_bc_flags = [
        (0, 0),
        (0, 1),
        (1, 1),
    ]
    cube_ef_flags = [
        (0, 0),
        (0, 1),
        (1, 0),
        (1, 1),
    ]

    expected = []
    for gb, gc in rollup_bc_flags:
        for ge, gf in cube_ef_flags:
            groups = {}
            for a, b, c, e, f, amount in MIX_ROWS:
                key = (
                    a,
                    None if gb else b,
                    None if gc else c,
                    None if ge else e,
                    None if gf else f,
                )
                groups.setdefault(key, [0, 0])
                groups[key][0] += amount
                groups[key][1] += 1

            for key, (amount_sum, row_counts) in groups.items():
                expected.append((gb, gc, ge, gf, *key, amount_sum, row_counts))

    expected.sort(
        key=lambda row: (
            row[4],  # a
            row[0],  # grouping(b)
            row[1],  # grouping(c)
            row[2],  # grouping(e)
            row[3],  # grouping(f)
            _nulls_first(row[5]),
            _nulls_first(row[6]),
            _nulls_first(row[7]),
            _nulls_first(row[8]),
        )
    )
    return expected


ISC_DSQL_TOKEN_UNK_ERR = 335544634
ISC_DSQL_COMMAND_ERR = 335544570
ISC_DSQL_AGG_COLUMN_ERR = 335544824
ISC_DSQL_CTE_WRONG_CLAUSE = 336397231


INVALID_EXTENSION_PLACEMENT = [
    pytest.param(
        """
        select rollup(region)
        from gs_invalid_sales
        """,
        'rollup(region)',
        id='rollup_in_select_list',
    ),
    pytest.param(
        """
        select cube(region, dept)
        from gs_invalid_sales
        """,
        'cube(region, dept)',
        id='cube_in_select_list',
    ),
    pytest.param(
        """
        select id
        from gs_invalid_sales
        where rollup(region) is not null
        """,
        'rollup(region)',
        id='rollup_in_where',
    ),
    pytest.param(
        """
        select id
        from gs_invalid_sales
        order by cube(region, dept)
        """,
        'cube(region, dept)',
        id='cube_in_order_by',
    ),
    pytest.param(
        """
        select region, cast(sum(amount) as integer)
        from gs_invalid_sales
        group by region
        having grouping sets ((region)) is not null
        """,
        'grouping sets ((region))',
        id='grouping_sets_in_having_expression',
    ),
]


INVALID_GROUP_BY_SYNTAX = [
    pytest.param(
        """
        select region, cast(sum(amount) as integer)
        from gs_invalid_sales
        group by grouping sets region
        """,
        'grouping sets ((region))',
        id='grouping_sets_without_parenthesized_list',
    ),
    pytest.param(
        """
        select region, cast(sum(amount) as integer)
        from gs_invalid_sales
        group by grouping sets ((region),)
        """,
        'grouping sets ((region))',
        id='grouping_sets_trailing_comma',
    ),
    pytest.param(
        """
        select region, cast(sum(amount) as integer)
        from gs_invalid_sales
        group by rollup(region,)
        """,
        'rollup(region)',
        id='rollup_trailing_comma',
    ),
    pytest.param(
        """
        select region, dept, cast(sum(amount) as integer)
        from gs_invalid_sales
        group by cube(, region, dept)
        """,
        'cube(region, dept)',
        id='cube_leading_comma',
    ),
    pytest.param(
        """
        select cast(sum(amount) as integer)
        from gs_invalid_sales
        group by grouping sets ()
        """,
        'grouping sets (())',
        id='empty_grouping_sets_list',
    ),
]


INVALID_GROUPING_FUNCTION_USAGE = [
    pytest.param(
        """
        select grouping(region)
        from gs_invalid_sales
        """,
        'is only allowed with ROLLUP, CUBE or GROUPING SETS',
        id='grouping_without_extended_group_by',
    ),
    pytest.param(
        """
        select region, cast(grouping(dept) as integer), cast(sum(amount) as integer)
        from gs_invalid_sales
        group by region
        """,
        'is only allowed with ROLLUP, CUBE or GROUPING SETS',
        id='grouping_argument_not_in_extended_grouping',
    ),
    pytest.param(
        """
        select region, cast(grouping_id(region, dept) as integer), cast(sum(amount) as integer)
        from gs_invalid_sales
        group by region
        """,
        'is only allowed with ROLLUP, CUBE or GROUPING SETS',
        id='grouping_id_without_extended_grouping',
    ),
    pytest.param(
        """
        select region, cast(grouping_id(region, dept) as integer), cast(sum(amount) as integer)
        from gs_invalid_sales
        group by cube(region)
        """,
        'argument must match a grouping expression',
        id='grouping_id_argument_missing_from_grouping_item',
    ),
    pytest.param(
        """
        select region, cast(grouping_id(upper(region)) as integer), cast(sum(amount) as integer)
        from gs_invalid_sales
        group by cube(region)
        """,
        'argument must match a grouping expression',
        id='grouping_id_expression_not_matching_grouping_expression',
    ),
    pytest.param(
        """
        select region, cast(grouping(region, dept) as integer), cast(sum(amount) as integer)
        from gs_invalid_sales
        group by cube(region)
        """,
        'argument must match a grouping expression',
        id='multiargument_grouping_argument_missing_from_grouping_item',
    ),
    pytest.param(
        """
        select region, cast(sum(amount) as integer)
        from gs_invalid_sales
        where grouping(region) = 0
        group by rollup(region)
        """,
        'is not allowed in the WHERE clause',
        id='grouping_function_in_where',
    ),
]


INVALID_GROUP_BY_SEMANTICS = [
    pytest.param(
        """
        select region, dept, amount
        from gs_invalid_sales
        group by rollup(region, dept)
        """,
        id='non_aggregated_measure_not_grouped',
    ),
    pytest.param(
        """
        select region, product, cast(sum(amount) as integer)
        from gs_invalid_sales
        group by cube(region, dept)
        """,
        id='non_aggregated_dimension_not_grouped',
    ),
    pytest.param(
        """
        select region, cast(sum(amount) as integer)
        from gs_invalid_sales
        group by rollup(dept)
        """,
        id='select_column_not_covered_by_rollup',
    ),
]


@pytest.mark.version('>=6.0')
def test_1_basic_grouping_sets_rollup_cube_and_regressions(act: Action):
    # 1. Explicit GROUPING SETS:
    #    (region, dept), (region), (dept), ().
    #    GROUPING() flags distinguish subtotal NULLs from real data NULLs.
    _assert_rows(
        act,
        'explicit grouping sets with real NULL values and grand total',
        """
        select
            cast(grouping(region) as integer) as g_region,
            cast(grouping(dept) as integer) as g_dept,
            region,
            dept,
            cast(sum(amount) as integer) as amount_sum,
            cast(count(*) as integer) as row_counts
        from gs_sales
        where fiscal_year = 2024
        group by grouping sets ((region, dept), (region), (dept), ())
        order by g_region, g_dept, region nulls first, dept nulls first
        """,
        [
            (0, 0, None,    'HARDWARE',  12, 1),
            (0, 0, 'EAST',  None,        10, 1),
            (0, 0, 'EAST',  'HARDWARE',  25, 1),
            (0, 0, 'NORTH', 'HARDWARE',  35, 2),
            (0, 0, 'NORTH', 'SOFTWARE',  60, 1),
            (0, 0, 'SOUTH', 'HARDWARE',  40, 1),
            (0, 0, 'SOUTH', 'SOFTWARE',  50, 1),
            (0, 1, None,    None,        12, 1),
            (0, 1, 'EAST',  None,        35, 2),
            (0, 1, 'NORTH', None,        95, 3),
            (0, 1, 'SOUTH', None,        90, 2),
            (1, 0, None,    None,        10, 1),
            (1, 0, None,    'HARDWARE', 112, 5),
            (1, 0, None,    'SOFTWARE', 110, 2),
            (1, 1, None,    None,       232, 8),
        ],
    )

    # 2. ROLLUP(region, dept) should produce:
    #    (region, dept), (region), ().
    _assert_rows(
        act,
        'rollup(region, dept)',
        """
        select
            cast(grouping(region) as integer) as g_region,
            cast(grouping(dept) as integer) as g_dept,
            region,
            dept,
            cast(sum(amount) as integer) as amount_sum,
            cast(count(*) as integer) as row_counts
        from gs_sales
        where fiscal_year = 2024
        group by rollup(region, dept)
        order by g_region, g_dept, region nulls first, dept nulls first
        """,
        [
            (0, 0, None,    'HARDWARE',  12, 1),
            (0, 0, 'EAST',  None,        10, 1),
            (0, 0, 'EAST',  'HARDWARE',  25, 1),
            (0, 0, 'NORTH', 'HARDWARE',  35, 2),
            (0, 0, 'NORTH', 'SOFTWARE',  60, 1),
            (0, 0, 'SOUTH', 'HARDWARE',  40, 1),
            (0, 0, 'SOUTH', 'SOFTWARE',  50, 1),
            (0, 1, None,    None,        12, 1),
            (0, 1, 'EAST',  None,        35, 2),
            (0, 1, 'NORTH', None,        95, 3),
            (0, 1, 'SOUTH', None,        90, 2),
            (1, 1, None,    None,       232, 8),
        ],
    )

    # 3. CUBE(region, dept) is equivalent to the four explicit grouping sets
    #    above for two dimensions.
    _assert_rows(
        act,
        'cube(region, dept)',
        """
        select
            cast(grouping(region) as integer) as g_region,
            cast(grouping(dept) as integer) as g_dept,
            region,
            dept,
            cast(sum(amount) as integer) as amount_sum,
            cast(count(*) as integer) as row_counts
        from gs_sales
        where fiscal_year = 2024
        group by cube(region, dept)
        order by g_region, g_dept, region nulls first, dept nulls first
        """,
        [
            (0, 0, None,    'HARDWARE',  12, 1),
            (0, 0, 'EAST',  None,        10, 1),
            (0, 0, 'EAST',  'HARDWARE',  25, 1),
            (0, 0, 'NORTH', 'HARDWARE',  35, 2),
            (0, 0, 'NORTH', 'SOFTWARE',  60, 1),
            (0, 0, 'SOUTH', 'HARDWARE',  40, 1),
            (0, 0, 'SOUTH', 'SOFTWARE',  50, 1),
            (0, 1, None,    None,        12, 1),
            (0, 1, 'EAST',  None,        35, 2),
            (0, 1, 'NORTH', None,        95, 3),
            (0, 1, 'SOUTH', None,        90, 2),
            (1, 0, None,    None,        10, 1),
            (1, 0, None,    'HARDWARE', 112, 5),
            (1, 0, None,    'SOFTWARE', 110, 2),
            (1, 1, None,    None,       232, 8),
        ],
    )

    # 4. Focused NULL-disambiguation check:
    #    Both rows below have REGION = NULL, but only the second one is the grand total.
    _assert_rows(
        act,
        'GROUPING() must distinguish real NULL data from subtotal NULL',
        """
        select
            cast(grouping(region) as integer) as g_region,
            region,
            cast(sum(amount) as integer) as amount_sum
        from gs_sales
        where fiscal_year = 2024
        group by grouping sets ((region), ())
        order by g_region, region nulls first
        """,
        [
            (0, None,     12),
            (0, 'EAST',   35),
            (0, 'NORTH',  95),
            (0, 'SOUTH',  90),
            (1, None,    232),
        ],
    )

    # 5. HAVING must be applied to every grouping set, including subtotals.
    _assert_rows(
        act,
        'HAVING with grouping sets',
        """
        select
            cast(grouping(region) as integer) as g_region,
            cast(grouping(dept) as integer) as g_dept,
            region,
            dept,
            cast(sum(amount) as integer) as amount_sum
        from gs_sales
        where fiscal_year = 2024
        group by grouping sets ((region, dept), (region), ())
        having sum(amount) >= 90
        order by g_region, g_dept, region nulls first, dept nulls first
        """,
        [
            (0, 1, 'NORTH', None,  95),
            (0, 1, 'SOUTH', None,  90),
            (1, 1, None,    None, 232),
        ],
    )

    # 6. Regression: ordinary GROUP BY / HAVING / positional ORDER BY
    #    must remain unchanged.
    _assert_rows(
        act,
        'ordinary group by with having and order by positions',
        """
        select
            region,
            dept,
            cast(sum(amount) as integer) as amount_sum
        from gs_sales
        where fiscal_year = 2024
        group by region, dept
        having sum(amount) >= 35
        order by 3 desc, 1, 2
        """,
        [
            ('NORTH', 'SOFTWARE', 60),
            ('SOUTH', 'SOFTWARE', 50),
            ('SOUTH', 'HARDWARE', 40),
            ('NORTH', 'HARDWARE', 35),
        ],
    )

    # 7. Regression: ORDER BY 1 in a GROUPING SETS query must use the first
    #    visible select-list item (REGION), not an internally added hidden column.
    #    REGION is NULL for the grand total, so with NULLS FIRST the total row
    #    must be first.
    _assert_rows(
        act,
        'grouping sets order by visible column position 1',
        """
        select
            region,
            cast(sum(amount) as integer) as amount_sum
        from gs_sales
        where fiscal_year = 2024
          and region is not null
        group by grouping sets ((region), ())
        order by 1 nulls first
        """,
        [
            (None,    220),
            ('EAST',   35),
            ('NORTH',  95),
            ('SOUTH',  90),
        ],
    )

    # 8. Regression: ORDER BY 2 must use AMOUNT_SUM, not REGION or a hidden column.
    _assert_rows(
        act,
        'grouping sets order by visible column position 2',
        """
        select
            region,
            cast(sum(amount) as integer) as amount_sum
        from gs_sales
        where fiscal_year = 2024
          and region is not null
        group by grouping sets ((region), ())
        order by 2 desc
        """,
        [
            (None,    220),
            ('NORTH',  95),
            ('SOUTH',  90),
            ('EAST',   35),
        ],
    )

    # 9. Regression: ORDER BY position must also work when GROUPING() is visible.
    #    Here ORDER BY 3 must sort by AMOUNT_SUM.
    _assert_rows(
        act,
        'grouping sets with visible grouping flag and order by position 3',
        """
        select
            cast(grouping(region) as integer) as g_region,
            region,
            cast(sum(amount) as integer) as amount_sum
        from gs_sales
        where fiscal_year = 2024
          and region is not null
        group by grouping sets ((region), ())
        order by 3 desc
        """,
        [
            (1, None,    220),
            (0, 'NORTH',  95),
            (0, 'SOUTH',  90),
            (0, 'EAST',   35),
        ],
    )


@pytest.mark.version('>=6.0')
def test_2_grouping_id_bit_order(act: Action):
    # GROUPING_ID(region, dept) must match the GROUPING() flags where REGION is
    # the most significant bit and DEPT is the least significant bit:
    #   detail           -> 0b00 = 0
    #   region subtotal  -> 0b01 = 1
    #   dept subtotal    -> 0b10 = 2
    #   grand total      -> 0b11 = 3
    _assert_rows(
        act,
        'GROUPING_ID bit order for CUBE(region, dept)',
        """
        select
            cast(grouping(region) as integer) as g_region,
            cast(grouping(dept) as integer) as g_dept,
            cast(grouping_id(region, dept) as integer) as gid,
            region,
            dept,
            cast(sum(amount) as integer) as amount_sum
        from gs_sales
        where fiscal_year = 2024
        group by cube(region, dept)
        order by gid, region nulls first, dept nulls first
        """,
        [
            (0, 0, 0, None,    'HARDWARE',  12),
            (0, 0, 0, 'EAST',  None,        10),
            (0, 0, 0, 'EAST',  'HARDWARE',  25),
            (0, 0, 0, 'NORTH', 'HARDWARE',  35),
            (0, 0, 0, 'NORTH', 'SOFTWARE',  60),
            (0, 0, 0, 'SOUTH', 'HARDWARE',  40),
            (0, 0, 0, 'SOUTH', 'SOFTWARE',  50),
            (0, 1, 1, None,    None,        12),
            (0, 1, 1, 'EAST',  None,        35),
            (0, 1, 1, 'NORTH', None,        95),
            (0, 1, 1, 'SOUTH', None,        90),
            (1, 0, 2, None,    None,        10),
            (1, 0, 2, None,    'HARDWARE', 112),
            (1, 0, 2, None,    'SOFTWARE', 110),
            (1, 1, 3, None,    None,       232),
        ],
    )


@pytest.mark.version('>=6.0')
def test_3_mixed_grouping_items_with_rollup_and_cube(act: Action):
    # Mixed grouping items: one ordinary grouping item, one ROLLUP, and one CUBE.
    # This covers the syntax shape:
    #   GROUP BY a, ROLLUP(b, c), CUBE(e, f)
    # and verifies that GROUPING_ID(a, b, c, e, f) follows the same flags as
    # GROUPING() for all expanded grouping sets.
    _assert_rows(
        act,
        'mixed group by items: a, rollup(b, c), cube(e, f)',
        """
        select
            cast(grouping_id(a, b, c, e, f) as integer) as gid,
            cast(grouping(a) as integer) as ga,
            cast(grouping(b) as integer) as gb,
            cast(grouping(c) as integer) as gc,
            cast(grouping(e) as integer) as ge,
            cast(grouping(f) as integer) as gf,
            a,
            b,
            c,
            e,
            f,
            cast(sum(amount) as integer) as amount_sum,
            cast(count(*) as integer) as row_counts
        from gs_mix_sales
        group by a, rollup(b, c), cube(e, f)
        order by a, gid, b nulls first, c nulls first, e nulls first, f nulls first
        """,
        _expected_mixed_grouping_rows(),
    )

    # Positional ORDER BY must continue to count only visible columns even when
    # mixed grouping items require several hidden grouping expressions internally.
    _assert_rows(
        act,
        'mixed grouping order by visible select-list positions',
        """
        select
            a,
            cast(grouping_id(a, b, c, e, f) as integer) as gid,
            cast(sum(amount) as integer) as amount_sum
        from gs_mix_sales
        group by a, rollup(b, c), cube(e, f)
        order by 1 desc, 2 desc, 3 desc
        rows 6
        """,
        [
            ('Z', 15, 40),
            ('Z', 14, 40),
            ('Z', 13, 40),
            ('Z', 12, 40),
            ('Z', 7, 40),
            ('Z', 6, 40),
        ],
    )


@pytest.mark.version('>=6.0')
def test_4_window_functions_over_grouped_rows(act: Action):
    # Window functions over the grouped result. The inner query produces the
    # GROUPING SETS/CUBE rows; the outer query applies analytic functions to those
    # rows. This is the practical shape used by applications that rank detail rows,
    # subtotal rows and total rows independently.
    _assert_rows(
        act,
        'window functions over cube result partitioned by GROUPING_ID',
        """
        select
            gid,
            region,
            dept,
            amount_sum,
            cast(sum(amount_sum) over (partition by gid) as integer) as gid_level_total,
            cast(row_number() over (
                partition by gid
                order by amount_sum desc, region nulls first, dept nulls first
            ) as integer) as rn_in_gid
        from (
            select
                cast(grouping_id(region, dept) as integer) as gid,
                region,
                dept,
                cast(sum(amount) as integer) as amount_sum
            from gs_sales
            where fiscal_year = 2024
            group by cube(region, dept)
        ) q
        order by gid, rn_in_gid
        """,
        [
            (0, 'NORTH', 'SOFTWARE',  60, 232, 1),
            (0, 'SOUTH', 'SOFTWARE',  50, 232, 2),
            (0, 'SOUTH', 'HARDWARE',  40, 232, 3),
            (0, 'NORTH', 'HARDWARE',  35, 232, 4),
            (0, 'EAST',  'HARDWARE',  25, 232, 5),
            (0, None,    'HARDWARE',  12, 232, 6),
            (0, 'EAST',  None,        10, 232, 7),
            (1, 'NORTH', None,        95, 232, 1),
            (1, 'SOUTH', None,        90, 232, 2),
            (1, 'EAST',  None,        35, 232, 3),
            (1, None,    None,        12, 232, 4),
            (2, None,    'HARDWARE', 112, 232, 1),
            (2, None,    'SOFTWARE', 110, 232, 2),
            (2, None,    None,        10, 232, 3),
            (3, None,    None,       232, 232, 1),
        ],
    )

    # Positional ORDER BY in the outer query must refer to the visible outer
    # select-list, not to hidden columns inherited from grouped subqueries.
    _assert_rows(
        act,
        'window query order by visible positions after grouping sets subquery',
        """
        select
            gid,
            amount_sum,
            cast(row_number() over (partition by gid order by amount_sum desc) as integer) as rn_in_gid
        from (
            select
                cast(grouping_id(region, dept) as integer) as gid,
                region,
                dept,
                cast(sum(amount) as integer) as amount_sum
            from gs_sales
            where fiscal_year = 2024
            group by cube(region, dept)
        ) q
        order by 1 desc, 3, 2 desc
        rows 5
        """,
        [
            (3, 232, 1),
            (2, 112, 1),
            (2, 110, 2),
            (2, 10, 3),
            (1, 95, 1),
        ],
    )

@pytest.mark.version('>=6.0')
def test_5_hidden_grouping_columns_do_not_leak_from_derived_table(act: Action):
    _assert_rows(
        act,
        'hidden columns must not leak through derived table SELECT *',
        """
        select *
        from (
            select
                region,
                dept,
                cast(sum(amount) as integer) as amount_sum
            from gs_regression_sales
            group by cube(region, dept)
        ) q
        order by region nulls first, dept nulls first, amount_sum
        """,
        [
            (None,    None,       190),
            (None,    'HARDWARE', 100),
            (None,    'SOFTWARE',  90),
            ('EAST',  None,        25),
            ('EAST',  'HARDWARE',  25),
            ('NORTH', None,        95),
            ('NORTH', 'HARDWARE',  35),
            ('NORTH', 'SOFTWARE',  60),
            ('SOUTH', None,        70),
            ('SOUTH', 'HARDWARE',  40),
            ('SOUTH', 'SOFTWARE',  30),
        ],
    )


@pytest.mark.version('>=6.0')
def test_6_hidden_grouping_columns_do_not_leak_from_cte(act: Action):
    _assert_rows(
        act,
        'hidden columns must not leak through CTE SELECT *',
        """
        with q as (
            select
                cast(grouping_id(region, dept) as integer) as gid,
                region,
                dept,
                cast(sum(amount) as integer) as amount_sum
            from gs_regression_sales
            group by cube(region, dept)
        )
        select *
        from q
        order by 1, 2 nulls first, 3 nulls first, 4
        """,
        [
            (0, 'EAST',  'HARDWARE',  25),
            (0, 'NORTH', 'HARDWARE',  35),
            (0, 'NORTH', 'SOFTWARE',  60),
            (0, 'SOUTH', 'HARDWARE',  40),
            (0, 'SOUTH', 'SOFTWARE',  30),
            (1, 'EAST',  None,        25),
            (1, 'NORTH', None,        95),
            (1, 'SOUTH', None,        70),
            (2, None,    'HARDWARE', 100),
            (2, None,    'SOFTWARE',  90),
            (3, None,    None,       190),
        ],
    )


@pytest.mark.version('>=6.0')
def test_7_grouping_id_is_usable_in_having(act: Action):
    _assert_rows(
        act,
        'GROUPING_ID in HAVING',
        """
        select
            cast(grouping_id(region, dept) as integer) as gid,
            region,
            dept,
            cast(sum(amount) as integer) as amount_sum
        from gs_regression_sales
        group by cube(region, dept)
        having grouping_id(region, dept) in (1, 3)
        order by gid, region nulls first
        """,
        [
            (1, 'EAST',  None,  25),
            (1, 'NORTH', None,  95),
            (1, 'SOUTH', None,  70),
            (3, None,    None, 190),
        ],
    )


@pytest.mark.version('>=6.0')
def test_8_rollup_with_expressions_and_matching_grouping_id_arguments(act: Action):
    _assert_rows(
        act,
        'ROLLUP over expressions with GROUPING_ID on the same expressions',
        """
        select
            cast(grouping_id(extract(year from sold_at), upper(region)) as integer) as gid,
            cast(extract(year from sold_at) as integer) as sold_year,
            upper(region) as region_upper,
            cast(sum(amount) as integer) as amount_sum
        from gs_regression_sales
        group by rollup(extract(year from sold_at), upper(region))
        order by gid, sold_year nulls first, region_upper nulls first
        """,
        [
            (0, 2024, 'NORTH',  95),
            (0, 2024, 'SOUTH',  40),
            (0, 2025, 'EAST',   25),
            (0, 2025, 'SOUTH',  30),
            (1, 2024, None,    135),
            (1, 2025, None,     55),
            (3, None, None,    190),
        ],
    )


@pytest.mark.version('>=6.0')
def test_9_distinct_aggregate_and_count_star_with_rollup(act: Action):
    _assert_rows(
        act,
        'aggregate variants with ROLLUP',
        """
        select
            cast(grouping_id(region, dept) as integer) as gid,
            region,
            dept,
            cast(count(*) as integer) as row_counts,
            cast(count(distinct product) as integer) as distinct_products,
            cast(sum(amount) as integer) as amount_sum
        from gs_regression_sales
        group by rollup(region, dept)
        order by gid, region nulls first, dept nulls first
        """,
        [
            (0, 'EAST',  'HARDWARE', 1, 1,  25),
            (0, 'NORTH', 'HARDWARE', 2, 2,  35),
            (0, 'NORTH', 'SOFTWARE', 1, 1,  60),
            (0, 'SOUTH', 'HARDWARE', 1, 1,  40),
            (0, 'SOUTH', 'SOFTWARE', 1, 1,  30),
            (1, 'EAST',  None,       1, 1,  25),
            (1, 'NORTH', None,       3, 3,  95),
            (1, 'SOUTH', None,       2, 2,  70),
            (3, None,    None,       6, 3, 190),
        ],
    )


@pytest.mark.version('>=6.0')
def test_10_positional_order_by_with_alias_collision(act: Action):
    _assert_rows(
        act,
        'positional ORDER BY with potentially confusing aliases',
        """
        select
            s.region as amount_sum,
            cast(sum(s.amount) as integer) as region
        from gs_regression_sales s
        group by rollup(s.region)
        order by 1 nulls first, 2 desc
        """,
        [
            (None,    190),
            ('EAST',   25),
            ('NORTH',  95),
            ('SOUTH',  70),
        ],
    )


@pytest.mark.version('>=6.0')
@pytest.mark.parametrize('sql, valid_group_by', INVALID_EXTENSION_PLACEMENT)
def test_11_grouping_extensions_rejected_outside_group_by(
    act: Action, sql: str, valid_group_by: str,
):
    _assert_sql_fails(act, sql, ISC_DSQL_TOKEN_UNK_ERR, valid_group_by=valid_group_by)


@pytest.mark.version('>=6.0')
@pytest.mark.parametrize('sql, valid_group_by', INVALID_GROUP_BY_SYNTAX)
def test_12_malformed_group_by_extension_syntax_is_rejected(
    act: Action, sql: str, valid_group_by: str,
):
    _assert_sql_fails(act, sql, ISC_DSQL_TOKEN_UNK_ERR, valid_group_by=valid_group_by)


@pytest.mark.version('>=6.0')
@pytest.mark.parametrize('sql, expected_detail', INVALID_GROUPING_FUNCTION_USAGE)
def test_13_invalid_grouping_and_grouping_id_usage_is_rejected(
    act: Action, sql: str, expected_detail: str,
):
    _assert_sql_fails(act, sql, ISC_DSQL_COMMAND_ERR, expected_detail=expected_detail)


@pytest.mark.version('>=6.0')
@pytest.mark.parametrize('sql', INVALID_GROUP_BY_SEMANTICS)
def test_14_extended_group_by_does_not_relax_standard_group_by_rules(act: Action, sql: str):
    _assert_sql_fails(act, sql, ISC_DSQL_AGG_COLUMN_ERR)


@pytest.mark.version('>=6.0')
def test_15_mixed_grouping_without_grouping_id(act: Action):
    _assert_rows(
        act,
        'GROUP BY a, ROLLUP(b, c), CUBE(e, f) without GROUPING_ID()',
        """
        select
            cast(grouping(b) as integer) as g_b,
            cast(grouping(c) as integer) as g_c,
            cast(grouping(e) as integer) as g_e,
            cast(grouping(f) as integer) as g_f,
            a,
            b,
            c,
            e,
            f,
            cast(sum(amount) as integer) as amount_sum,
            cast(count(*) as integer) as row_counts
        from gs_no_gid_mix_sales
        group by a, rollup(b, c), cube(e, f)
        order by
            a,
            g_b,
            g_c,
            g_e,
            g_f,
            b nulls first,
            c nulls first,
            e nulls first,
            f nulls first
        """,
        _expected_mixed_grouping_rows_without_grouping_id(),
    )


@pytest.mark.version('>=6.0')
def test_16_window_functions_over_grouped_rows_without_grouping_id(act: Action):
    _assert_rows(
        act,
        'window functions over CUBE result without GROUPING_ID()',
        """
        with grouped as (
            select
                cast(grouping(region) as integer) as g_region,
                cast(grouping(dept) as integer) as g_dept,
                region,
                dept,
                cast(sum(amount) as integer) as amount_sum
            from gs_no_gid_sales
            group by cube(region, dept)
        )
        select
            g_region,
            g_dept,
            region,
            dept,
            amount_sum,
            cast(row_number() over (
                partition by g_region, g_dept
                order by amount_sum desc, region nulls first, dept nulls first
            ) as integer) as rn,
            cast(sum(amount_sum) over (partition by g_region, g_dept) as integer) as partition_sum
        from grouped
        order by g_region, g_dept, rn
        """,
        [
            (0, 0, 'NORTH', 'SOFTWARE',  60, 1, 190),
            (0, 0, 'SOUTH', 'HARDWARE',  40, 2, 190),
            (0, 0, 'NORTH', 'HARDWARE',  35, 3, 190),
            (0, 0, 'SOUTH', 'SOFTWARE',  30, 4, 190),
            (0, 0, 'EAST',  'HARDWARE',  25, 5, 190),
            (0, 1, 'NORTH', None,        95, 1, 190),
            (0, 1, 'SOUTH', None,        70, 2, 190),
            (0, 1, 'EAST',  None,        25, 3, 190),
            (1, 0, None,    'HARDWARE', 100, 1, 190),
            (1, 0, None,    'SOFTWARE',  90, 2, 190),
            (1, 1, None,    None,       190, 1, 190),
        ],
    )


@pytest.mark.version('>=6.0')
def test_17_rollup_with_expressions_without_grouping_id(act: Action):
    _assert_rows(
        act,
        'ROLLUP over expressions with GROUPING() only',
        """
        select
            cast(grouping(extract(year from sold_at)) as integer) as g_year,
            cast(grouping(upper(region)) as integer) as g_region_upper,
            cast(extract(year from sold_at) as integer) as sold_year,
            upper(region) as region_upper,
            cast(sum(amount) as integer) as amount_sum
        from gs_no_gid_sales
        group by rollup(extract(year from sold_at), upper(region))
        order by g_year, g_region_upper, sold_year nulls first, region_upper nulls first
        """,
        [
            (0, 0, 2024, 'NORTH',  95),
            (0, 0, 2024, 'SOUTH',  40),
            (0, 0, 2025, 'EAST',   25),
            (0, 0, 2025, 'SOUTH',  30),
            (0, 1, 2024, None,    135),
            (0, 1, 2025, None,     55),
            (1, 1, None, None,    190),
        ],
    )


@pytest.mark.version('>=6.0')
def test_18_positional_order_by_ignores_hidden_columns_without_grouping_id(act: Action):
    _assert_rows(
        act,
        'ORDER BY 1 with hidden grouping columns but without GROUPING_ID()',
        """
        select
            coalesce(region, '<TOTAL>') as visible_region,
            cast(sum(amount) as integer) as amount_sum
        from gs_no_gid_sales
        group by rollup(region)
        order by 1
        """,
        [
            ('<TOTAL>', 190),
            ('EAST',    25),
            ('NORTH',   95),
            ('SOUTH',   70),
        ],
    )


@pytest.mark.version('>=6.0')
def test_19_grouping_extensions_compile_in_selectable_procedure_blr(act: Action):
    with act.db.connect() as con:
        cur = con.cursor()
        cur.execute(
            """
            recreate procedure gs_psql_rollup_proc
            returns (
                gid integer,
                g_region integer,
                region varchar(10),
                amount_sum integer
            )
            as
            begin
                for
                    select
                        cast(grouping_id(region) as integer),
                        cast(grouping(region) as integer),
                        region,
                        cast(sum(amount) as integer)
                    from gs_sales
                    where fiscal_year = 2024
                      and region is not null
                    group by rollup(region)
                    order by 1, 3
                    into :gid, :g_region, :region, :amount_sum
                do
                    suspend;
            end
            """
        )
        con.commit()

    _assert_rows(
        act,
        'stored procedure BLR with ROLLUP, GROUPING and GROUPING_ID',
        """
        select gid, g_region, region, amount_sum
        from gs_psql_rollup_proc
        order by gid, region nulls first
        """,
        [
            (0, 0, 'EAST',   35),
            (0, 0, 'NORTH',  95),
            (0, 0, 'SOUTH',  90),
            (1, 1, None,    220),
        ],
    )


@pytest.mark.version('>=6.0')
def test_20_grouping_extensions_compile_in_execute_block(act: Action):
    _assert_rows(
        act,
        'EXECUTE BLOCK with GROUPING SETS and GROUPING_ID',
        """
        execute block
        returns (
            gid integer,
            dept varchar(10),
            amount_sum integer
        )
        as
        begin
            for
                select
                    cast(grouping_id(dept) as integer),
                    dept,
                    cast(sum(amount) as integer)
                from gs_sales
                where fiscal_year = 2024
                group by grouping sets ((dept), ())
                order by 1, 2 nulls first
                into :gid, :dept, :amount_sum
            do
                suspend;
        end
        """,
        [
            (0, None,        10),
            (0, 'HARDWARE', 112),
            (0, 'SOFTWARE', 110),
            (1, None,       232),
        ],
    )


@pytest.mark.version('>=6.0')
def test_21_grouping_extensions_compile_in_trigger_blr(act: Action):
    with act.db.connect() as con:
        cur = con.cursor()
        cur.execute(
            """
            recreate trigger gs_psql_trigger_log_bi for gs_psql_trigger_log
            active before insert
            as
            begin
                select cast(sum(amount) as integer)
                from gs_sales
                where fiscal_year = 2024
                group by rollup(region)
                having grouping(region) = 1
                into new.amount_sum;
            end
            """
        )
        cur.execute("delete from gs_psql_trigger_log")
        cur.execute("insert into gs_psql_trigger_log (id) values (1)")
        con.commit()

    _assert_rows(
        act,
        'trigger BLR with ROLLUP and GROUPING in HAVING',
        """
        select id, amount_sum
        from gs_psql_trigger_log
        """,
        [
            (1, 232),
        ],
    )


@pytest.mark.version('>=6.0')
def test_22_empty_grouping_set_and_duplicate_grouping_sets(act: Action):
    _assert_rows(
        act,
        'GROUP BY () returns one group for non-empty input',
        """
        select cast(sum(amount) as integer) as amount_sum
        from gs_sales
        where fiscal_year = 2024
        group by ()
        """,
        [
            (232,),
        ],
    )

    _assert_rows(
        act,
        'GROUP BY () returns one group for empty input',
        """
        select
            cast(count(*) as integer) as row_counts,
            cast(sum(amount) as integer) as amount_sum
        from gs_sales
        where fiscal_year = 1900
        group by ()
        """,
        [
            (0, None),
        ],
    )

    _assert_rows(
        act,
        'duplicate grouping sets are preserved by default',
        """
        select
            cast(grouping(region) as integer) as g_region,
            region,
            cast(sum(amount) as integer) as amount_sum
        from gs_sales
        where fiscal_year = 2024
          and region = 'NORTH'
        group by grouping sets ((region), (region), ())
        order by g_region, region nulls first
        """,
        [
            (0, 'NORTH', 95),
            (0, 'NORTH', 95),
            (1, None,    95),
        ],
    )

    _assert_rows(
        act,
        'GROUP BY DISTINCT removes duplicate grouping sets',
        """
        select
            cast(grouping(region) as integer) as g_region,
            region,
            cast(sum(amount) as integer) as amount_sum
        from gs_sales
        where fiscal_year = 2024
          and region = 'NORTH'
        group by distinct grouping sets ((region), (region), ())
        order by g_region, region nulls first
        """,
        [
            (0, 'NORTH', 95),
            (1, None,    95),
        ],
    )


@pytest.mark.version('>=6.0')
def test_23_grouping_functions_in_order_by_without_selecting_them(act: Action):
    _assert_rows(
        act,
        'ORDER BY GROUPING() without selecting the grouping flag',
        """
        select
            region,
            cast(sum(amount) as integer) as amount_sum
        from gs_sales
        where fiscal_year = 2024
          and region is not null
        group by grouping sets ((region), ())
        order by grouping(region) desc, region
        """,
        [
            (None,    220),
            ('EAST',   35),
            ('NORTH',  95),
            ('SOUTH',  90),
        ],
    )

    _assert_rows(
        act,
        'ORDER BY GROUPING_ID() without selecting the grouping id',
        """
        select
            region,
            dept,
            cast(sum(amount) as integer) as amount_sum
        from gs_sales
        where fiscal_year = 2024
          and region is not null
        group by cube(region, dept)
        order by grouping_id(region, dept), region, dept nulls first
        rows 8
        """,
        [
            ('EAST',  None,        10),
            ('EAST',  'HARDWARE',  25),
            ('NORTH', 'HARDWARE',  35),
            ('NORTH', 'SOFTWARE',  60),
            ('SOUTH', 'HARDWARE',  40),
            ('SOUTH', 'SOFTWARE',  50),
            ('EAST',  None,        35),
            ('NORTH', None,        95),
        ],
    )


@pytest.mark.version('>=6.0')
def test_24_grouping_extensions_compile_in_view_blr(act: Action):
    with act.db.connect() as con:
        cur = con.cursor()
        cur.execute(
            """
            recreate view gs_rollup_view (
                gid,
                g_region,
                region,
                amount_sum
            )
            as
            select
                cast(grouping_id(region) as integer),
                cast(grouping(region) as integer),
                region,
                cast(sum(amount) as integer)
            from gs_sales
            where fiscal_year = 2024
              and region is not null
            group by rollup(region)
            """
        )
        con.commit()

    _assert_rows(
        act,
        'view BLR with ROLLUP, GROUPING and GROUPING_ID',
        """
        select gid, g_region, region, amount_sum
        from gs_rollup_view
        order by gid, region nulls first
        """,
        [
            (0, 0, 'EAST',   35),
            (0, 0, 'NORTH',  95),
            (0, 0, 'SOUTH',  90),
            (1, 1, None,    220),
        ],
    )


@pytest.mark.version('>=6.0')
def test_25_select_distinct_ignores_hidden_grouping_columns(act: Action):
    _assert_rows(
        act,
        'SELECT DISTINCT must not include hidden grouping columns',
        """
        select distinct
            region
        from gs_sales
        where fiscal_year = 2024
        group by grouping sets ((region), ())
        order by 1 nulls first
        """,
        [
            (None,),
            ('EAST',),
            ('NORTH',),
            ('SOUTH',),
        ],
    )

    _assert_rows(
        act,
        'SELECT DISTINCT must collapse duplicate grouping sets by visible output',
        """
        select distinct
            region
        from gs_sales
        where fiscal_year = 2024
          and region = 'NORTH'
        group by grouping sets ((region), (region))
        order by 1
        """,
        [
            ('NORTH',),
        ],
    )


@pytest.mark.version('>=6.0')
def test_26_composite_grouping_items_are_expanded_as_units(act: Action):
    _assert_rows(
        act,
        'ROLLUP with composite grouping item',
        """
        select
            cast(grouping_id(region, dept, product) as integer) as gid,
            cast(grouping(region) as integer) as g_region,
            cast(grouping(dept) as integer) as g_dept,
            cast(grouping(product) as integer) as g_product,
            region,
            dept,
            product,
            cast(sum(amount) as integer) as amount_sum
        from gs_sales
        where fiscal_year = 2024
          and region = 'NORTH'
        group by rollup(region, (dept, product))
        order by gid, region nulls first, dept nulls first, product nulls first
        """,
        [
            (0, 0, 0, 0, 'NORTH', 'HARDWARE', 'HAMMER', 20),
            (0, 0, 0, 0, 'NORTH', 'HARDWARE', 'SAW',    15),
            (0, 0, 0, 0, 'NORTH', 'SOFTWARE', 'IDE',    60),
            (3, 0, 1, 1, 'NORTH', None,       None,     95),
            (7, 1, 1, 1, None,    None,       None,     95),
        ],
    )


@pytest.mark.version('>=6.0')
def test_27_window_function_in_same_select_as_grouping_sets(act: Action):
    _assert_rows(
        act,
        'window function in the same SELECT as GROUPING SETS',
        """
        select
            region,
            cast(sum(amount) as integer) as amount_sum,
            cast(row_number() over (order by sum(amount) desc, region nulls first) as integer) as rn
        from gs_sales
        where fiscal_year = 2024
          and region is not null
        group by grouping sets ((region), ())
        order by rn
        """,
        [
            (None, 220, 1),
            ('NORTH', 95, 2),
            ('SOUTH', 90, 3),
            ('EAST', 35, 4),
        ],
    )


@pytest.mark.version('>=6.0')
def test_28_rollup_nested_inside_grouping_sets(act: Action):
    _assert_rows(
        act,
        'ROLLUP nested inside GROUPING SETS',
        """
        select
            cast(grouping_id(region, dept, product) as integer) as gid,
            cast(grouping(region) as integer) as g_region,
            cast(grouping(dept) as integer) as g_dept,
            cast(grouping(product) as integer) as g_product,
            region,
            dept,
            product,
            cast(sum(amount) as integer) as amount_sum
        from gs_sales
        where fiscal_year = 2024
          and region = 'NORTH'
        group by grouping sets ((region), rollup(dept, product))
        order by gid, region nulls first, dept nulls first, product nulls first
        """,
        [
            (3, 0, 1, 1, 'NORTH', None,       None,     95),
            (4, 1, 0, 0, None,    'HARDWARE', 'HAMMER', 20),
            (4, 1, 0, 0, None,    'HARDWARE', 'SAW',    15),
            (4, 1, 0, 0, None,    'SOFTWARE', 'IDE',    60),
            (5, 1, 0, 1, None,    'HARDWARE', None,     35),
            (5, 1, 0, 1, None,    'SOFTWARE', None,     60),
            (7, 1, 1, 1, None,    None,       None,     95),
        ],
    )


@pytest.mark.version('>=6.0')
def test_29_multiargument_grouping_function(act: Action):
    _assert_rows(
        act,
        'multiargument GROUPING bit mask matches GROUPING_ID',
        """
        select
            cast(grouping(region, dept) as integer) as grouping_mask,
            cast(grouping_id(region, dept) as integer) as grouping_id_mask,
            cast(grouping(region) as integer) as g_region,
            cast(grouping(dept) as integer) as g_dept,
            region,
            dept,
            cast(sum(amount) as integer) as amount_sum
        from gs_sales
        where fiscal_year = 2024
        group by cube(region, dept)
        order by grouping_mask, region nulls first, dept nulls first
        """,
        [
            (0, 0, 0, 0, None,    'HARDWARE',  12),
            (0, 0, 0, 0, 'EAST',  None,        10),
            (0, 0, 0, 0, 'EAST',  'HARDWARE',  25),
            (0, 0, 0, 0, 'NORTH', 'HARDWARE',  35),
            (0, 0, 0, 0, 'NORTH', 'SOFTWARE',  60),
            (0, 0, 0, 0, 'SOUTH', 'HARDWARE',  40),
            (0, 0, 0, 0, 'SOUTH', 'SOFTWARE',  50),
            (1, 1, 0, 1, None,    None,        12),
            (1, 1, 0, 1, 'EAST',  None,        35),
            (1, 1, 0, 1, 'NORTH', None,        95),
            (1, 1, 0, 1, 'SOUTH', None,        90),
            (2, 2, 1, 0, None,    None,        10),
            (2, 2, 1, 0, None,    'HARDWARE', 112),
            (2, 2, 1, 0, None,    'SOFTWARE', 110),
            (3, 3, 1, 1, None,    None,       232),
        ],
    )

    _assert_rows(
        act,
        'multiargument GROUPING in HAVING and ORDER BY',
        """
        select
            region,
            dept,
            cast(sum(amount) as integer) as amount_sum
        from gs_sales
        where fiscal_year = 2024
          and region is not null
        group by cube(region, dept)
        having grouping(region, dept) in (1, 3)
        order by grouping(region, dept), region nulls first
        """,
        [
            ('EAST',  None,  35),
            ('NORTH', None,  95),
            ('SOUTH', None,  90),
            (None,    None, 220),
        ],
    )


@pytest.mark.version('>=6.0')
def test_30_rollup_with_case_and_iif_expressions(act: Action):
    _assert_rows(
        act,
        'ROLLUP over CASE and IIF expressions',
        """
        select
            cast(grouping_id(
                cast(case
                    when region in ('NORTH', 'EAST') then 'NE'
                    when region is null then 'UNKNOWN'
                    else 'OTHER'
                end as varchar(10)),
                cast(iif(qty >= 3, 'BULK', 'SINGLE') as varchar(10))
            ) as integer) as gid,
            cast(grouping(
                cast(case
                    when region in ('NORTH', 'EAST') then 'NE'
                    when region is null then 'UNKNOWN'
                    else 'OTHER'
                end as varchar(10))
            ) as integer) as g_area,
            cast(grouping(cast(iif(qty >= 3, 'BULK', 'SINGLE') as varchar(10))) as integer) as g_qty,
            cast(case
                when region in ('NORTH', 'EAST') then 'NE'
                when region is null then 'UNKNOWN'
                else 'OTHER'
            end as varchar(10)) as area_bucket,
            cast(iif(qty >= 3, 'BULK', 'SINGLE') as varchar(10)) as qty_bucket,
            cast(sum(amount) as integer) as amount_sum,
            cast(count(*) as integer) as row_counts
        from gs_sales
        where fiscal_year = 2024
        group by rollup(
            cast(case
                when region in ('NORTH', 'EAST') then 'NE'
                when region is null then 'UNKNOWN'
                else 'OTHER'
            end as varchar(10)),
            cast(iif(qty >= 3, 'BULK', 'SINGLE') as varchar(10))
        )
        order by gid, area_bucket nulls first, qty_bucket nulls first
        """,
        [
            (0, 0, 0, 'NE     ', 'BULK  ',  85, 2),
            (0, 0, 0, 'NE     ', 'SINGLE',  45, 3),
            (0, 0, 0, 'OTHER  ', 'BULK  ',  40, 1),
            (0, 0, 0, 'OTHER  ', 'SINGLE',  50, 1),
            (0, 0, 0, 'UNKNOWN', 'SINGLE',  12, 1),
            (1, 0, 1, 'NE     ', None,     130, 5),
            (1, 0, 1, 'OTHER  ', None,      90, 2),
            (1, 0, 1, 'UNKNOWN', None,      12, 1),
            (3, 1, 1, None,      None,     232, 8),
        ],
    )


@pytest.mark.version('>=6.0')
def test_31_grouping_sets_with_string_and_date_expressions(act: Action):
    _assert_rows(
        act,
        'GROUPING SETS over EXTRACT, COALESCE, concatenation and SUBSTRING',
        """
        select
            cast(grouping_id(
                extract(year from sold_at),
                coalesce(region, 'NO_REGION') || ':' || substring(product from 1 for 1)
            ) as integer) as gid,
            cast(grouping(extract(year from sold_at)) as integer) as g_year,
            cast(grouping(
                coalesce(region, 'NO_REGION') || ':' || substring(product from 1 for 1)
            ) as integer) as g_key,
            cast(extract(year from sold_at) as integer) as sold_year,
            coalesce(region, 'NO_REGION') || ':' || substring(product from 1 for 1) as region_product_key,
            cast(sum(amount) as integer) as amount_sum
        from gs_regression_sales
        group by grouping sets (
            (
                extract(year from sold_at),
                coalesce(region, 'NO_REGION') || ':' || substring(product from 1 for 1)
            ),
            (extract(year from sold_at)),
            (coalesce(region, 'NO_REGION') || ':' || substring(product from 1 for 1)),
            ()
        )
        order by gid, sold_year nulls first, region_product_key nulls first
        """,
        [
            (0, 0, 0, 2024, 'NORTH:H', 20),
            (0, 0, 0, 2024, 'NORTH:I', 60),
            (0, 0, 0, 2024, 'NORTH:S', 15),
            (0, 0, 0, 2024, 'SOUTH:H', 40),
            (0, 0, 0, 2025, 'EAST:S',  25),
            (0, 0, 0, 2025, 'SOUTH:I', 30),
            (1, 0, 1, 2024, None,     135),
            (1, 0, 1, 2025, None,      55),
            (2, 1, 0, None, 'EAST:S',  25),
            (2, 1, 0, None, 'NORTH:H', 20),
            (2, 1, 0, None, 'NORTH:I', 60),
            (2, 1, 0, None, 'NORTH:S', 15),
            (2, 1, 0, None, 'SOUTH:H', 40),
            (2, 1, 0, None, 'SOUTH:I', 30),
            (3, 1, 1, None, None,     190),
        ],
    )


@pytest.mark.version('>=6.0')
def test_32_cube_with_nested_case_coalesce_and_upper_expressions(act: Action):
    _assert_rows(
        act,
        'CUBE over nested CASE, COALESCE and UPPER expressions',
        """
        select
            cast(grouping(
                cast(case when amount >= 40 then 'HIGH' else 'LOW' end as varchar(10)),
                upper(coalesce(dept, 'NO_DEPT'))
            ) as integer) as grouping_mask,
            cast(case when amount >= 40 then 'HIGH' else 'LOW' end as varchar(10)) as amount_band,
            upper(coalesce(dept, 'NO_DEPT')) as dept_key,
            cast(sum(amount) as integer) as amount_sum,
            cast(count(*) as integer) as row_counts
        from gs_sales
        where fiscal_year = 2024
        group by cube(
            cast(case when amount >= 40 then 'HIGH' else 'LOW' end as varchar(10)),
            upper(coalesce(dept, 'NO_DEPT'))
        )
        having grouping(
            cast(case when amount >= 40 then 'HIGH' else 'LOW' end as varchar(10)),
            upper(coalesce(dept, 'NO_DEPT'))
        ) <> 3
        order by grouping_mask, amount_band nulls first, dept_key nulls first
        """,
        [
            (0, 'HIGH', 'HARDWARE',  40, 1),
            (0, 'HIGH', 'SOFTWARE', 110, 2),
            (0, 'LOW ', 'HARDWARE',  72, 4),
            (0, 'LOW ', 'NO_DEPT',   10, 1),
            (1, 'HIGH', None,       150, 3),
            (1, 'LOW ', None,        82, 5),
            (2, None,   'HARDWARE', 112, 5),
            (2, None,   'NO_DEPT',   10, 1),
            (2, None,   'SOFTWARE', 110, 2),
        ],
    )


@pytest.mark.version('>=6.0')
def test_33_union_all_with_grouping_sets_and_ordinary_group_by(act: Action):
    _assert_rows(
        act,
        'UNION ALL combining grouping sets and ordinary GROUP BY',
        """
        select kind, g_region, region, amount_sum
        from (
            select
                'GS' as kind,
                cast(grouping(region) as integer) as g_region,
                region,
                cast(sum(amount) as integer) as amount_sum
            from gs_sales
            where fiscal_year = 2024
              and region in ('NORTH', 'SOUTH')
            group by grouping sets ((region), ())

            union all

            select
                'GB' as kind,
                0 as g_region,
                region,
                cast(sum(amount) as integer) as amount_sum
            from gs_sales
            where fiscal_year = 2024
              and region in ('NORTH', 'SOUTH')
            group by region
        ) u
        order by kind, g_region, region nulls first, amount_sum
        """,
        [
            ('GB', 0, 'NORTH',  95),
            ('GB', 0, 'SOUTH',  90),
            ('GS', 0, 'NORTH',  95),
            ('GS', 0, 'SOUTH',  90),
            ('GS', 1, None,    185),
        ],
    )


@pytest.mark.version('>=6.0')
def test_34_union_distinct_between_two_grouping_sets_queries(act: Action):
    _assert_rows(
        act,
        'UNION DISTINCT over two grouping sets queries removes duplicates',
        """
        select g_region, region, amount_sum
        from (
            select
                cast(grouping(region) as integer) as g_region,
                region,
                cast(sum(amount) as integer) as amount_sum
            from gs_sales
            where fiscal_year = 2024
              and region in ('NORTH', 'SOUTH')
            group by grouping sets ((region), ())

            union

            select
                cast(grouping(region) as integer) as g_region,
                region,
                cast(sum(amount) as integer) as amount_sum
            from gs_sales
            where fiscal_year = 2024
              and region in ('NORTH', 'SOUTH')
            group by rollup(region)
        ) u
        order by g_region, region nulls first
        """,
        [
            (0, 'NORTH',  95),
            (0, 'SOUTH',  90),
            (1, None,    185),
        ],
    )


@pytest.mark.version('>=6.0')
def test_35_nested_union_all_with_grouping_sets_rollup_and_plain_group_by(act: Action):
    _assert_rows(
        act,
        'nested UNION ALL with grouping sets, rollup and plain group by',
        """
        select src, gid, region, dept, amount_sum
        from (
            select
                'A' as src,
                cast(grouping_id(region, dept) as integer) as gid,
                region,
                dept,
                cast(sum(amount) as integer) as amount_sum
            from gs_sales
            where fiscal_year = 2024
              and region = 'NORTH'
            group by grouping sets ((region, dept), (region))

            union all

            select
                'B' as src,
                cast(grouping_id(region, dept) as integer) as gid,
                region,
                dept,
                cast(sum(amount) as integer) as amount_sum
            from gs_sales
            where fiscal_year = 2024
              and region = 'SOUTH'
            group by rollup(region, dept)

            union all

            select
                'C' as src,
                0 as gid,
                region,
                dept,
                cast(sum(amount) as integer) as amount_sum
            from gs_sales
            where fiscal_year = 2024
              and region = 'EAST'
            group by region, dept
        ) u
        order by src, gid, region nulls first, dept nulls first
        """,
        [
            ('A', 0, 'NORTH', 'HARDWARE', 35),
            ('A', 0, 'NORTH', 'SOFTWARE', 60),
            ('A', 1, 'NORTH', None,       95),
            ('B', 0, 'SOUTH', 'HARDWARE', 40),
            ('B', 0, 'SOUTH', 'SOFTWARE', 50),
            ('B', 1, 'SOUTH', None,       90),
            ('B', 3, None,    None,       90),
            ('C', 0, 'EAST',  None,       10),
            ('C', 0, 'EAST',  'HARDWARE', 25),
        ],
    )


@pytest.mark.version('>=6.0')
def test_36_named_window_in_same_select_as_rollup(act: Action):
    _assert_rows(
        act,
        'named window in the same SELECT as ROLLUP',
        """
        select
            region,
            cast(sum(amount) as integer) as amount_sum,
            cast(row_number() over w as integer) as rn
        from gs_sales
        where fiscal_year = 2024
          and region is not null
        group by rollup(region)
        window w as (order by sum(amount) desc, region nulls first)
        order by rn
        """,
        [
            (None, 220, 1),
            ('NORTH', 95, 2),
            ('SOUTH', 90, 3),
            ('EAST', 35, 4),
        ],
    )


@pytest.mark.version('>=6.0')
def test_37_window_order_uses_hidden_aggregate_dependency(act: Action):
    _assert_rows(
        act,
        'window ORDER BY uses aggregate not present in the select list',
        """
        select
            region,
            cast(row_number() over (order by sum(amount) desc, region nulls first) as integer) as rn
        from gs_sales
        where fiscal_year = 2024
          and region is not null
        group by grouping sets ((region), ())
        order by rn
        """,
        [
            (None, 1),
            ('NORTH', 2),
            ('SOUTH', 3),
            ('EAST', 4),
        ],
    )


@pytest.mark.version('>=6.0')
def test_38_window_grouping_sets_union_all_and_cte(act: Action):
    _assert_rows(
        act,
        'window functions with grouping sets, rollup, union all and CTEs',
        """
        with base_sales as (
            select region, dept, amount
            from gs_sales
            where fiscal_year = 2024
              and region is not null
        ),
        combined as (
            select
                cast('GS' as varchar(4)) as src,
                cast(grouping_id(region, dept) as integer) as gid,
                region,
                dept,
                cast(sum(amount) as integer) as amount_sum,
                cast(row_number() over (
                    partition by grouping_id(region, dept)
                    order by sum(amount) desc, region nulls first, dept nulls first
                ) as integer) as branch_rn
            from base_sales
            group by grouping sets ((region, dept), (region), ())

            union all

            select
                cast('ROLL' as varchar(4)) as src,
                cast(grouping_id(region, dept) as integer) as gid,
                region,
                dept,
                cast(sum(amount) as integer) as amount_sum,
                cast(row_number() over (
                    partition by grouping_id(region, dept)
                    order by sum(amount) desc, region nulls first, dept nulls first
                ) as integer) as branch_rn
            from base_sales
            where region in ('NORTH', 'SOUTH')
            group by rollup(region, dept)
        ),
        ranked as (
            select
                src,
                gid,
                region,
                dept,
                amount_sum,
                branch_rn,
                cast(sum(amount_sum) over (
                    partition by src
                    order by gid, branch_rn, region nulls first, dept nulls first
                    rows between unbounded preceding and current row
                ) as integer) as running_amount
            from combined
        )
        select src, gid, region, dept, amount_sum, branch_rn, running_amount
        from ranked
        where gid <> 0
           or branch_rn <= 3
        order by src, gid, branch_rn, region nulls first, dept nulls first
        """,
        [
            ('GS',   0, 'NORTH', 'SOFTWARE',  60, 1,  60),
            ('GS',   0, 'SOUTH', 'SOFTWARE',  50, 2, 110),
            ('GS',   0, 'SOUTH', 'HARDWARE',  40, 3, 150),
            ('GS',   1, 'NORTH', None,        95, 1, 315),
            ('GS',   1, 'SOUTH', None,        90, 2, 405),
            ('GS',   1, 'EAST',  None,        35, 3, 440),
            ('GS',   3, None,    None,       220, 1, 660),
            ('ROLL', 0, 'NORTH', 'SOFTWARE',  60, 1,  60),
            ('ROLL', 0, 'SOUTH', 'SOFTWARE',  50, 2, 110),
            ('ROLL', 0, 'SOUTH', 'HARDWARE',  40, 3, 150),
            ('ROLL', 1, 'NORTH', None,        95, 1, 280),
            ('ROLL', 1, 'SOUTH', None,        90, 2, 370),
            ('ROLL', 3, None,    None,       185, 1, 555),
        ],
    )


@pytest.mark.version('>=6.0')
def test_39_grouping_functions_inside_window_partition_clause(act: Action):
    _assert_rows(
        act,
        'GROUPING and GROUPING_ID inside a window partition clause',
        """
        with grouped as (
            select
                cast(grouping_id(region, dept) as integer) as gid,
                cast(grouping(region) as integer) as g_region,
                region,
                dept,
                cast(sum(amount) as integer) as amount_sum,
                cast(row_number() over (
                    partition by grouping(region), grouping_id(region, dept)
                    order by sum(amount) desc, region nulls first, dept nulls first
                ) as integer) as rn_in_bucket
            from gs_sales
            where fiscal_year = 2024
              and region is not null
            group by grouping sets ((region, dept), (region), ())
        ),
        filtered as (
            select *
            from grouped
            where gid <> 0
               or rn_in_bucket <= 2
        ),
        ranked as (
            select
                gid,
                g_region,
                region,
                dept,
                amount_sum,
                rn_in_bucket,
                cast(count(*) over (partition by gid) as integer) as rows_in_gid,
                cast(sum(amount_sum) over (
                    order by gid, rn_in_bucket, region nulls first, dept nulls first
                    rows between unbounded preceding and current row
                ) as integer) as running_amount
            from filtered
        )
        select
            gid,
            g_region,
            region,
            dept,
            amount_sum,
            rn_in_bucket,
            rows_in_gid,
            running_amount
        from ranked
        order by gid, rn_in_bucket, region nulls first, dept nulls first
        """,
        [
            (0, 0, 'NORTH', 'SOFTWARE',  60, 1, 2,  60),
            (0, 0, 'SOUTH', 'SOFTWARE',  50, 2, 2, 110),
            (1, 0, 'NORTH', None,        95, 1, 3, 205),
            (1, 0, 'SOUTH', None,        90, 2, 3, 295),
            (1, 0, 'EAST',  None,        35, 3, 3, 330),
            (3, 1, None,    None,       220, 1, 1, 550),
        ],
    )


@pytest.mark.version('>=6.0')
def test_40_rollup_with_sum_and_row_number(act: Action):
    # Keep SUM unwrapped. A CAST or an alias changes the dependency walk.
    _assert_rows(
        act,
        'ROW_NUMBER alongside a regular aggregate',
        """
        select region, sum(amount), row_number() over (order by region nulls last)
        from gs_regression_sales
        group by rollup(region)
        order by region nulls last
        """,
        [
            ('EAST', 25, 1),
            ('NORTH', 95, 2),
            ('SOUTH', 70, 3),
            (None, 190, 4),
        ],
    )


@pytest.mark.version('>=6.0')
def test_41_rollup_with_running_sum_of_sums(act: Action):
    _assert_rows(
        act,
        'Window SUM includes the grand total after the detail rows',
        """
        select region, sum(amount),
               sum(sum(amount)) over (order by grouping(region), region)
        from gs_regression_sales
        group by rollup(region)
        order by region nulls last
        """,
        [
            ('EAST', 25, 25),
            ('NORTH', 95, 120),
            ('SOUTH', 70, 190),
            (None, 190, 380),
        ],
    )


@pytest.mark.version('>=6.0')
def test_42_grouping_in_window_filter(act: Action):
    # GROUPING occurs only in FILTER. The real NULL region counts as a detail group.
    _assert_rows(
        act,
        'Window FILTER excludes the grand total from the count',
        """
        select region, count(*) filter (where grouping(region) = 0) over ()
        from gs_sales
        group by rollup(region)
        order by region nulls last
        """,
        [
            ('EAST', 4),
            ('NORTH', 4),
            ('SOUTH', 4),
            (None, 4),
            (None, 4),
        ],
    )


@pytest.mark.version('>=6.0')
def test_43_correlated_subquery_references_rolled_up_column(act: Action):
    _assert_rows(
        act,
        'The outer region becomes NULL in the grand total and matches no inner rows',
        """
        select s.region, sum(s.amount),
               (select count(*) from gs_regression_sales s2 where s2.region = s.region)
        from gs_regression_sales s
        group by rollup(s.region)
        order by s.region nulls last
        """,
        [
            ('EAST', 25, 1),
            ('NORTH', 95, 3),
            ('SOUTH', 70, 2),
            (None, 190, 0),
        ],
    )


@pytest.mark.version('>=6.0')
@pytest.mark.parametrize('function', ['GROUPING', 'GROUPING_ID'])
@pytest.mark.parametrize('sql', [
    pytest.param('update gs_invalid_sales set amount = {fn}(region)', id='update'),
    pytest.param('insert into gs_invalid_sales (id, amount) values (6, {fn}(1))', id='insert'),
    pytest.param(
        'select 1 from gs_invalid_sales s join gs_invalid_sales s2 on {fn}(s.region) = 0',
        id='join_on',
    ),
])
def test_44_grouping_functions_rejected_in_dml_and_join(act: Action, function: str, sql: str):
    _assert_sql_fails(act, sql.format(fn=function), ISC_DSQL_COMMAND_ERR, expected_detail=function)


@pytest.mark.version('>=6.0')
def test_45_rollup_invalid_order_by_reports_correct_clause(act: Action):
    _assert_sql_fails(
        act,
        """
        select region, sum(amount)
        from gs_invalid_sales
        group by rollup(region)
        order by dept
        """,
        ISC_DSQL_AGG_COLUMN_ERR,
        expected_detail='ORDER BY',
    )


@pytest.mark.version('>=6.0')
def test_46_grouping_id_error_reports_function_name(act: Action):
    _assert_sql_fails(
        act,
        'select region, grouping_id(dept) from gs_invalid_sales group by region',
        ISC_DSQL_COMMAND_ERR,
        expected_detail='GROUPING_ID',
    )


@pytest.mark.version('>=6.0')
def test_47_rollup_preserves_parameter_bindings_on_reexecution(act: Action):
    sql = """
        select region, sum(amount) + cast(? as integer)
        from gs_regression_sales
        where amount >= ?
        group by rollup(region)
        order by region nulls last
    """
    with act.db.connect() as con:
        cur = con.cursor()
        with cur.prepare(sql) as stmt:
            cur.execute(stmt, (1, 25))
            assert cur.fetchall() == [('EAST', 26), ('NORTH', 61), ('SOUTH', 71), (None, 156)]

            cur.execute(stmt, (2, 30))
            assert cur.fetchall() == [('NORTH', 62), ('SOUTH', 72), (None, 132)]


@pytest.mark.version('>=6.0')
def test_48_rollup_wildcard_and_row_number_share_a_column(act: Action):
    # The window input must not make the region expanded from s.* ambiguous.
    _assert_rows(
        act,
        'ROW_NUMBER uses the rolled-up column from a derived table',
        """
        select s.*, row_number() over (order by s.region nulls last)
        from (select region from gs_regression_sales) s
        group by rollup(s.region)
        order by s.region nulls last
        """,
        [('EAST', 1), ('NORTH', 2), ('SOUTH', 3), (None, 4)],
    )


# The window numbers detail rows and subtotals in ascending order, then
# the outer ORDER BY reverses that order, starting with the grand total.
REGION_DEPT_ROLLUP_BY_RN_DESC = [
    (None, None, 9),
    ('SOUTH', None, 8),
    ('SOUTH', 'SOFTWARE', 7),
    ('SOUTH', 'HARDWARE', 6),
    ('NORTH', None, 5),
    ('NORTH', 'SOFTWARE', 4),
    ('NORTH', 'HARDWARE', 3),
    ('EAST', None, 2),
    ('EAST', 'HARDWARE', 1),
]


@pytest.mark.version('>=6.0')
@pytest.mark.parametrize('sort_key', [
    pytest.param('3', id='position'),
    pytest.param('rn', id='alias'),
])
def test_49_order_by_after_wildcard_expansion(act: Action, sort_key: str):
    _assert_rows(
        act,
        'ROW_NUMBER is the third visible column after expanding s.*',
        f"""
        select s.*, row_number() over (order by s.region nulls last, s.dept nulls last) as rn
        from (select region, dept from gs_regression_sales) s
        group by rollup(s.region, s.dept)
        order by {sort_key} desc
        """,
        REGION_DEPT_ROLLUP_BY_RN_DESC,
    )


@pytest.mark.version('>=6.0')
def test_50_rollup_with_group_and_window_counts(act: Action):
    _assert_rows(
        act,
        'COUNT(*) counts sales while COUNT(*) OVER () counts the four grouped rows',
        """
        select region, count(*), count(*) over ()
        from gs_regression_sales
        group by rollup(region)
        order by region nulls last
        """,
        [('EAST', 1, 4), ('NORTH', 3, 4), ('SOUTH', 2, 4), (None, 6, 4)],
    )


@pytest.mark.version('>=6.0')
def test_51_rollup_window_and_aggregate_only_in_order_by(act: Action):
    _assert_rows(
        act,
        'The hidden SUM and ROW_NUMBER sort the groups without adding result columns',
        """
        select region
        from gs_regression_sales
        group by rollup(region)
        order by row_number() over (order by sum(amount) desc)
        """,
        [(None,), ('NORTH',), ('SOUTH',), ('EAST',)],
    )


@pytest.mark.version('>=6.0')
@pytest.mark.parametrize('projection', [
    pytest.param('*', id='unqualified'),
    pytest.param('s.*', id='qualified'),
])
def test_52_rollup_wildcard_with_window_only_in_order_by(act: Action, projection: str):
    # Bare SELECT * has no explicit select list. This used to crash the server.
    _assert_rows(
        act,
        'Both wildcard forms return exactly the two visible grouping columns',
        f"""
        select {projection}
        from (select region, dept from gs_regression_sales) s
        group by rollup(s.region, s.dept)
        order by row_number() over (order by s.region nulls last, s.dept nulls last) desc
        """,
        [(region, dept) for region, dept, _ in REGION_DEPT_ROLLUP_BY_RN_DESC],
    )


@pytest.mark.version('>=6.0')
def test_53_grouping_sets_table_wildcard_with_row_number(act: Action):
    _assert_rows(
        act,
        'All five table columns precede the window result, including in the grand total',
        """
        select s.*, row_number() over (order by s.id nulls last) as rn
        from gs_invalid_sales s
        group by grouping sets ((s.id, s.region, s.dept, s.product, s.amount), ())
        order by rn
        """,
        [
            (1, 'NORTH', 'HARDWARE', 'HAMMER', 20, 1),
            (2, 'NORTH', 'HARDWARE', 'SAW', 15, 2),
            (3, 'NORTH', 'SOFTWARE', 'IDE', 60, 3),
            (4, 'SOUTH', 'HARDWARE', 'HAMMER', 40, 4),
            (5, 'SOUTH', 'SOFTWARE', 'IDE', 50, 5),
            (None, None, None, None, None, 6),
        ],
    )


@pytest.mark.version('>=6.0')
def test_54_rollup_window_rejects_ungrouped_wildcard_columns(act: Action):
    _assert_sql_fails(
        act,
        """
        select s.*, row_number() over (order by s.region)
        from gs_invalid_sales s
        group by rollup(s.region)
        """,
        ISC_DSQL_AGG_COLUMN_ERR,
        expected_detail='select list',
    )


@pytest.mark.version('>=6.0')
def test_55_correlated_expression_with_a_local_column(act: Action):
    # The unqualified DEPT belongs to S in the grouping key and to I in the subquery.
    _assert_rows(
        act,
        'Omitting the outer expression preserves the local department',
        """
        select s.region, s.region || dept,
               (select s.region || dept from gs_regression_sales i where i.id = 1)
        from gs_regression_sales s
        where s.region = 'NORTH'
        group by grouping sets ((s.region, s.region || dept), (s.region))
        order by 2 nulls last
        """,
        [
            ('NORTH', 'NORTHHARDWARE', 'NORTHHARDWARE'),
            ('NORTH', 'NORTHSOFTWARE', 'NORTHHARDWARE'),
            ('NORTH', None, 'NORTHHARDWARE'),
        ],
    )


@pytest.mark.version('>=6.0')
def test_56_correlated_rollup_across_two_levels(act: Action):
    _assert_rows(
        act,
        'EXISTS compares the intermediate row with the outer grouping key',
        """
        select s.region,
               (select count(*) from gs_regression_sales i
                where exists (select 1 from rdb$database where i.region = s.region))
        from gs_regression_sales s
        group by rollup(s.region)
        order by s.region nulls last
        """,
        [('EAST', 1), ('NORTH', 3), ('SOUTH', 2), (None, 0)],
    )


@pytest.mark.version('>=6.0')
@pytest.mark.parametrize('key', [
    pytest.param('s.region', id='qualified'),
    pytest.param('area', id='alias'),
    pytest.param('1', id='position'),
])
def test_57_correlated_rollup_from_derived_table(act: Action, key: str):
    _assert_rows(
        act,
        'The correlated field resolves to the same derived column for each grouping syntax',
        f"""
        select s.region as area,
               (select count(*) from gs_regression_sales i where i.region = s.region)
        from (select region from gs_regression_sales) s
        group by rollup({key})
        order by area nulls last
        """,
        [('EAST', 1), ('NORTH', 3), ('SOUTH', 2), (None, 0)],
    )


@pytest.mark.version('>=6.0')
def test_58_correlated_cte_key_in_having(act: Action):
    _assert_rows(
        act,
        'HAVING keeps only regions with multiple sales and excludes the grand total',
        """
        with sales as (select region, amount from gs_regression_sales)
        select s.region, sum(s.amount)
        from sales s
        group by rollup(s.region)
        having (select count(*) from gs_regression_sales i where i.region = s.region) > 1
        order by s.region
        """,
        [('NORTH', 95), ('SOUTH', 70)],
    )


@pytest.mark.version('>=6.0')
def test_59_correlated_subquery_only_in_order_by(act: Action):
    _assert_rows(
        act,
        'The grand total sorts first because its correlated count is zero',
        """
        select s.region, sum(s.amount)
        from gs_regression_sales s
        group by rollup(s.region)
        order by (select count(*) from gs_regression_sales i where i.region = s.region)
        """,
        [(None, 190), ('EAST', 25), ('SOUTH', 70), ('NORTH', 95)],
    )


@pytest.mark.version('>=6.0')
def test_60_correlated_subquery_inside_rollup_aggregate(act: Action):
    # The subquery runs for each sale. The grand total is 1*1 + 3*3 + 2*2.
    _assert_rows(
        act,
        'SUM sees the original region of every input row',
        """
        select s.region,
               sum((select count(*) from gs_regression_sales i where i.region = s.region))
        from gs_regression_sales s
        group by rollup(s.region)
        order by s.region nulls last
        """,
        [('EAST', 1), ('NORTH', 9), ('SOUTH', 4), (None, 14)],
    )


@pytest.mark.version('>=6.0')
def test_61_correlated_subquery_before_rollup_in_where(act: Action):
    _assert_rows(
        act,
        'WHERE filters the detail rows before computing the grand total',
        """
        select s.region, sum(s.amount)
        from gs_regression_sales s
        where (select count(*) from gs_regression_sales i where i.region = s.region) > 1
        group by rollup(s.region)
        order by s.region nulls last
        """,
        [('NORTH', 95), ('SOUTH', 70), (None, 165)],
    )


@pytest.mark.version('>=6.0')
def test_62_cube_correlated_counts_for_independent_keys(act: Action):
    _assert_rows(
        act,
        'Each correlated count is zero only when its own grouping key is absent',
        """
        select s.region, s.dept,
               (select count(*) from gs_regression_sales i where i.region = s.region),
               (select count(*) from gs_regression_sales i where i.dept = s.dept)
        from gs_regression_sales s
        group by cube(s.region, s.dept)
        order by s.region nulls last, s.dept nulls last
        """,
        [
            ('EAST', 'HARDWARE', 1, 4),
            ('EAST', None, 1, 0),
            ('NORTH', 'HARDWARE', 3, 4),
            ('NORTH', 'SOFTWARE', 3, 2),
            ('NORTH', None, 3, 0),
            ('SOUTH', 'HARDWARE', 2, 4),
            ('SOUTH', 'SOFTWARE', 2, 2),
            ('SOUTH', None, 2, 0),
            (None, 'HARDWARE', 0, 4),
            (None, 'SOFTWARE', 0, 2),
            (None, None, 0, 0),
        ],
    )


@pytest.mark.version('>=6.0')
def test_63_distinct_correlated_subqueries_with_row_number(act: Action):
    _assert_rows(
        act,
        'COUNT and SUM keep separate results when a window consumes the grouped rows',
        """
        select s.region,
               (select count(*) from gs_regression_sales i where i.region = s.region),
               (select sum(i.amount) from gs_regression_sales i where i.region = s.region),
               row_number() over (order by s.region nulls last) as rn
        from gs_regression_sales s
        group by rollup(s.region)
        order by rn
        """,
        [('EAST', 1, 25, 1), ('NORTH', 3, 95, 2), ('SOUTH', 2, 70, 3), (None, 0, None, 4)],
    )


@pytest.mark.version('>=6.0')
def test_64_correlated_subquery_in_window_order_by(act: Action):
    _assert_rows(
        act,
        'ROW_NUMBER ranks the groups by their correlated counts before the final sort',
        """
        select s.region,
               row_number() over (
                   order by (select count(*) from gs_regression_sales i where i.region = s.region)
               )
        from gs_regression_sales s
        group by rollup(s.region)
        order by s.region nulls last
        """,
        [('EAST', 2), ('NORTH', 4), ('SOUTH', 3), (None, 1)],
    )


@pytest.mark.version('>=6.0')
def test_65_correlated_cast_grouping_key(act: Action):
    _assert_rows(
        act,
        'The correlated CAST follows the grouping expression through the grand total',
        """
        select cast(s.amount as bigint),
               (select cast(s.amount as bigint) from rdb$database)
        from gs_regression_sales s
        group by rollup(cast(s.amount as bigint))
        order by 1 nulls last
        """,
        [(15, 15), (20, 20), (25, 25), (30, 30), (40, 40), (60, 60), (None, None)],
    )


@pytest.mark.version('>=6.0')
def test_66_correlated_overlapping_grouping_keys(act: Action):
    # UPPER(region) still needs its argument in the set that omits the bare region.
    _assert_rows(
        act,
        'The outer and correlated expressions use the same active grouping key',
        """
        select s.region, upper(s.region), (select upper(s.region) from rdb$database)
        from gs_regression_sales s
        group by grouping sets ((upper(s.region)), (s.region))
        order by 1 nulls last, 2 nulls last
        """,
        [
            ('EAST', None, None),
            ('NORTH', None, None),
            ('SOUTH', None, None),
            (None, 'EAST', 'EAST'),
            (None, 'NORTH', 'NORTH'),
            (None, 'SOUTH', 'SOUTH'),
        ],
    )


@pytest.mark.version('>=6.0')
@pytest.mark.parametrize('outer_field', [
    pytest.param('s.dept', id='ungrouped-column'),
    pytest.param('z.region', id='same-name-different-source'),
])
def test_67_correlated_ungrouped_field_is_rejected(act: Action, outer_field: str):
    _assert_sql_fails(
        act,
        f"""
        select s.region,
               (select count(*) from gs_regression_sales i where i.region = {outer_field})
        from gs_regression_sales s
        join gs_regression_sales z on z.id = s.id
        group by rollup(s.region)
        """,
        ISC_DSQL_AGG_COLUMN_ERR,
        expected_detail='select list',
    )


@pytest.mark.version('>=6.0')
def test_68_correlated_rollup_preserves_parameter_bindings(act: Action):
    sql = """
        select s.region,
               (select count(*) from gs_regression_sales i
                where i.region = s.region and i.amount >= ?)
        from gs_regression_sales s
        group by rollup(s.region)
        order by s.region nulls last
    """
    with act.db.connect() as con:
        cur = con.cursor()
        with cur.prepare(sql) as stmt:
            cur.execute(stmt, (20,))
            assert cur.fetchall() == [('EAST', 1), ('NORTH', 2), ('SOUTH', 2), (None, 0)]

            cur.execute(stmt, (40,))
            assert cur.fetchall() == [('EAST', 0), ('NORTH', 1), ('SOUTH', 1), (None, 0)]


@pytest.mark.version('>=6.0')
def test_69_correlated_rollup_with_real_null_region(act: Action):
    _assert_rows(
        act,
        'Null-safe correlation matches the real NULL region for both NULL grouping keys',
        """
        select s.region, grouping(s.region),
               (select count(*) from gs_sales i where i.region is not distinct from s.region)
        from gs_sales s
        group by rollup(s.region)
        order by 2, 1 nulls last
        """,
        [('EAST', 0, 2), ('NORTH', 0, 4), ('SOUTH', 0, 3), (None, 0, 1), (None, 1, 1)],
    )


# Matching each SELECT expression against each grouping key used to compile
# scalar subqueries repeatedly, exhausting the context IDs during prepare
# (SQLSTATE 54001). One input row gives exactly one result per grouping set.
_CONTEXT_KEYS = ('s.amount', 's.region', 's.dept', 's.product', 's.sold_at', 's.id')


@pytest.mark.version('>=6.0')
@pytest.mark.parametrize('key_count, suffix', [
    pytest.param(4, '', id='plain'),
    pytest.param(4, ' as n', id='alias'),
    pytest.param(4, ' + 0', id='add-zero'),
    pytest.param(4, ' + 0 as n', id='add-zero-and-alias'),
    pytest.param(5, '', id='five-keys'),
])
def test_70_cube_contexts_with_correlated_count(act: Action, key_count: int, suffix: str):
    # The four-key query used to succeed only without the alias or arithmetic.
    keys = ', '.join(_CONTEXT_KEYS[:key_count])
    half = 2 ** (key_count - 1)
    _assert_rows(
        act,
        'The correlated count matches three NORTH sales only when REGION is present',
        f"""
        select (select count(*) from gs_regression_sales i where i.region = s.region){suffix}
        from gs_regression_sales s
        where s.id = 1
        group by cube ({keys})
        order by 1
        """,
        [(0,)] * half + [(3,)] * half,
    )


@pytest.mark.version('>=6.0')
@pytest.mark.parametrize('key_count', [5, 6])
@pytest.mark.parametrize('expression, correlated', [
    pytest.param('(select s.amount from rdb$database)', True, id='correlated'),
    pytest.param('(select s.amount from rdb$database) + 0', True, id='add-zero'),
    pytest.param('(select 1 from rdb$database)', False, id='constant'),
])
def test_71_cube_contexts_with_scalar_subquery(
    act: Action, key_count: int, expression: str, correlated: bool,
):
    keys = ', '.join(_CONTEXT_KEYS[:key_count])
    half = 2 ** (key_count - 1)
    expected = [(20,)] * half + [(None,)] * half if correlated else [(1,)] * (2 ** key_count)
    _assert_rows(
        act,
        'Only the correlated subquery depends on whether AMOUNT is grouped',
        f"""
        select {expression}
        from gs_regression_sales s
        where s.id = 1
        group by cube ({keys})
        order by 1 nulls last
        """,
        expected,
    )


@pytest.mark.version('>=6.0')
@pytest.mark.parametrize('key_count', [15, 16])
def test_72_rollup_contexts_with_scalar_subquery(act: Action, key_count: int):
    # Fifteen keys used to exceed the context limit with just sixteen branches.
    other_keys = ', '.join(f's.id + {i}' for i in range(1, key_count))
    _assert_rows(
        act,
        'Only the grand total omits the first ROLLUP key',
        f"""
        select (select s.amount from rdb$database)
        from gs_regression_sales s
        where s.id = 1
        group by rollup (s.amount, {other_keys})
        order by 1 nulls last
        """,
        [(20,)] * key_count + [(None,)],
    )


@pytest.mark.version('>=6.0')
@pytest.mark.parametrize('key_count, set_count', [
    (1, 64), (2, 52), (3, 43), (4, 37), (5, 32), (6, 29), (6, 32),
])
def test_73_grouping_sets_contexts_with_scalar_subquery(act: Action, key_count: int, set_count: int):
    # Each branch used to consume 3 + key_count context IDs, plus one for the UNION.
    # For each key count, try the first failing set count and also 32 sets for six keys.
    # Repeated sets are intentional and must retain their multiplicity.
    keys = _CONTEXT_KEYS[:key_count]
    subsets = (group for size in range(key_count, -1, -1) for group in combinations(keys, size))
    groups = list(islice(cycle(subsets), set_count))
    sets = ', '.join(f"({', '.join(group)})" for group in groups)
    with_amount = sum('s.amount' in group for group in groups)
    _assert_rows(
        act,
        'Each explicit grouping set contributes its own correlated value or NULL',
        f"""
        select (select s.amount from rdb$database)
        from gs_regression_sales s
        where s.id = 1
        group by grouping sets ({sets})
        order by 1 nulls last
        """,
        [(20,)] * with_amount + [(None,)] * (set_count - with_amount),
    )


@pytest.mark.version('>=6.0')
@pytest.mark.parametrize('group_by', [
    pytest.param('x.n', id='ordinary'),
    pytest.param('()', id='empty'),
    pytest.param('(x.n, x.n + 1)', id='composite'),
    pytest.param('rollup(x.n)', id='rollup'),
    pytest.param('cube(x.n)', id='cube'),
    pytest.param('grouping sets ((x.n), ())', id='grouping-sets'),
    pytest.param('x.n, rollup(x.n)', id='mixed-rollup'),
    pytest.param('(), x.n', id='mixed-empty'),
    pytest.param('distinct grouping sets ((x.n), (x.n))', id='distinct'),
    pytest.param('grouping sets (grouping sets ((x.n), ()))', id='nested'),
])
def test_74_recursive_cte_rejects_group_by_in_recursive_member(act: Action, group_by: str):
    # Extended grouping used to disappear when the recursive member was copied.
    _assert_sql_fails(
        act,
        f"""
        with recursive seq(n) as (
            select 1 from rdb$database
            union all
            select x.n + 1 from seq x where x.n < 3 group by {group_by}
        )
        select n from seq
        """,
        ISC_DSQL_CTE_WRONG_CLAUSE,
        expected_detail='GROUP BY',
    )


@pytest.mark.version('>=6.0')
@pytest.mark.parametrize('group_by, counts', [
    pytest.param('s.region', [1, 2, 3], id='ordinary'),
    pytest.param('()', [6], id='empty'),
    pytest.param('rollup(s.region)', [1, 2, 3, 6], id='rollup'),
    pytest.param('cube(s.region)', [1, 2, 3, 6], id='cube'),
    pytest.param('grouping sets ((s.region), ())', [1, 2, 3, 6], id='grouping-sets'),
])
def test_75_recursive_cte_allows_group_by_in_anchor(act: Action, group_by: str, counts: list):
    _assert_rows(
        act,
        'Each group in the anchor seeds one recursive row',
        f"""
        with recursive seq(n, lvl) as (
            select count(*), 0 from gs_regression_sales s group by {group_by}
            union all
            select x.n + 1, x.lvl + 1 from seq x where x.lvl = 0
        )
        select lvl, n from seq order by lvl, n
        """,
        [(0, n) for n in counts] + [(1, n + 1) for n in counts],
    )


@pytest.mark.version('>=6.0')
@pytest.mark.parametrize('group_by, expected', [
    pytest.param('mod(n, 2)', [(0, 1), (1, 2)], id='ordinary'),
    pytest.param('rollup(mod(n, 2))', [(0, 1), (1, 2), (None, 3)], id='rollup'),
])
def test_76_group_by_over_recursive_cte(act: Action, group_by: str, expected: list):
    _assert_rows(
        act,
        'The outer query groups the completed recursive result',
        f"""
        with recursive seq(n) as (
            select 1 from rdb$database
            union all
            select x.n + 1 from seq x where x.n < 3
        )
        select mod(n, 2), count(*) from seq
        group by {group_by}
        order by 1 nulls last
        """,
        expected,
    )


@pytest.mark.version('>=6.0')
@pytest.mark.parametrize('group_by', [
    pytest.param('s.region, s.dept, s.fiscal_year', id='flat'),
    pytest.param('(s.region, s.dept, s.fiscal_year)', id='one-list'),
    pytest.param('(s.region, s.dept), s.fiscal_year', id='leading-list'),
    pytest.param('s.region, (s.dept, s.fiscal_year)', id='trailing-list'),
    pytest.param('area, s.dept, s.fiscal_year', id='alias'),
    pytest.param('(1, 2), 3', id='positions'),
])
def test_77_ordinary_group_by_preserves_all_keys(act: Action, group_by: str):
    _assert_rows(
        act,
        'Parenthesized lists, aliases and positions preserve all three grouping keys',
        f"""
        select s.region as area, s.dept, s.fiscal_year, count(*), sum(s.amount)
        from gs_sales s
        where s.region in ('NORTH', 'SOUTH')
        group by {group_by}
        order by 1, 2, 3
        """,
        [
            ('NORTH', 'HARDWARE', 2024, 2, 35),
            ('NORTH', 'HARDWARE', 2025, 1, 22),
            ('NORTH', 'SOFTWARE', 2024, 1, 60),
            ('SOUTH', 'HARDWARE', 2024, 1, 40),
            ('SOUTH', 'SOFTWARE', 2024, 1, 50),
            ('SOUTH', 'SOFTWARE', 2025, 1, 30),
        ],
    )


@pytest.mark.version('>=6.0')
@pytest.mark.parametrize('group_by', ['region', '(region)', 'all region', 'distinct region'])
def test_78_ordinary_group_by_with_having(act: Action, group_by: str):
    _assert_rows(
        act,
        'ALL and DISTINCT preserve the input rows of each ordinary group',
        f"""
        select region, count(*), sum(amount) from gs_regression_sales
        group by {group_by}
        having count(*) > 1
        order by region
        """,
        [('NORTH', 3, 95), ('SOUTH', 2, 70)],
    )


@pytest.mark.version('>=6.0')
@pytest.mark.parametrize('group_by', ['(), region', 'region, ()'])
def test_79_empty_grouping_set_combined_with_ordinary_key(act: Action, group_by: str):
    _assert_rows(
        act,
        'An empty set combined with a regular key produces no extra grand total',
        f"""
        select region, grouping(region), sum(amount) from gs_regression_sales
        group by {group_by}
        order by region
        """,
        [('EAST', 0, 25), ('NORTH', 0, 95), ('SOUTH', 0, 70)],
    )


_SALES_GROUPS = [
    pytest.param('rollup(s.region, s.dept)', (0, 1, 3), id='rollup'),
    pytest.param('cube(s.region, s.dept)', (0, 1, 2, 3), id='cube'),
    pytest.param(
        'all grouping sets ((s.dept), (s.region), (s.region), (), ())',
        (2, 1, 1, 3, 3), id='repeated-subtotals',
    ),
    pytest.param(
        'distinct grouping sets (cube(s.region, s.dept), (s.region), ())',
        (0, 1, 2, 3), id='distinct-sets',
    ),
]


def _ordinary_groups(masks, aggregates, table='gs_sales', names=('region', 'dept')):
    """Build the reference query from ordinary groups, preserving duplicate sets."""
    branches = []
    for mask in masks:
        keys = []
        columns = []
        for name, bit in zip(names, (2, 1)):
            if mask & bit:
                columns.append(f'cast(null as type of column {table}.{name}) as {name}')
            else:
                keys.append(f's.{name}')
                columns.append(f's.{name}')
        group_by = ' group by ' + ', '.join(keys) if keys else ''
        branches.append(
            f"select {', '.join(columns)}, {mask} as gid, {aggregates} from {table} s{group_by}"
        )
    return ' union all '.join(branches)


@pytest.mark.version('>=6.0')
@pytest.mark.parametrize('group_by, masks', _SALES_GROUPS)
def test_80_mixed_aggregates_and_correlated_arguments(act: Action, group_by: str, masks: tuple):
    # The subqueries see detail rows. The same QTY and PRODUCT occur in several groups.
    aggregates = """
        count(*) as n,
        count(distinct cast(iif(mod(s.id, 2) = 0, lower(s.product) || ' ', s.product)
                            as varchar(12) character set utf8) collate unicode_ci_ai) as products,
        sum(distinct s.qty) filter (where s.fiscal_year = 2024) as units,
        avg(distinct cast(s.qty as numeric(12,2))) as avg_qty,
        sum(cast(s.amount as double precision) / 4) as quarter_amount,
        avg(cast(s.qty as double precision)) as mean_qty,
        sum(distinct case
            when s.qty > 1 then s.amount - coalesce(
                (select min(i.amount) from gs_sales i
                 where i.product = s.product and i.fiscal_year < s.fiscal_year), 0)
            else (select max(i.qty) from gs_sales i where i.region is not distinct from s.region)
        end) filter (where s.dept is not null) as score,
        sum(cast(100 / (s.qty - 1) as integer)) filter (where s.qty <> 1) as guarded
    """
    sql = f"""
        select s.region, s.dept, grouping_id(s.region, s.dept) as gid, {aggregates}
        from gs_sales s group by {group_by}
    """
    with act.db.connect() as con:
        cur = con.cursor()
        cur.execute(_ordinary_groups(masks, aggregates))
        expected = Counter(cur.fetchall())
        metadata = cur.description[3:]
        cur.execute(sql)
        assert cur.description[3:] == metadata
        assert Counter(cur.fetchall()) == expected


@pytest.mark.version('>=6.0')
@pytest.mark.parametrize('group_by, masks', _SALES_GROUPS)
def test_81_grouped_subquery_only_in_order_by(act: Action, group_by: str, masks: tuple):
    # Correlation crosses two query levels. Both outer keys can be real or generated NULLs.
    sort_key = """
        (select first 1 sum(i.amount * i.qty)
         from gs_sales i
         where i.region is not distinct from s.region
           and exists (select 1 from gs_sales x
                       where x.product = i.product and x.dept is not distinct from s.dept)
         group by i.product
         order by count(*) desc, i.product)
    """
    expected = _ordinary_groups(masks, 'sum(s.amount) as total, count(distinct s.qty) as kinds')
    reference = f"""
        select s.region, s.dept, s.gid, s.total
        from ({expected}) s
        order by {sort_key} desc nulls last,
                 case when s.gid = 0 then s.kinds else -s.kinds end desc,
                 s.gid, s.region nulls first, s.dept nulls first
    """
    _assert_rows(
        act, 'ORDER BY uses the current subtotal and its hidden aggregate',
        f"""
        select s.region, s.dept, grouping_id(s.region, s.dept), sum(s.amount)
        from gs_sales s group by {group_by}
        order by {sort_key} desc nulls last,
                 case when grouping_id(s.region, s.dept) = 0
                      then count(distinct s.qty) else -count(distinct s.qty) end desc,
                 3, 1 nulls first, 2 nulls first
        """,
        _fetch_rows(act, reference),
    )


@pytest.mark.version('>=6.0')
def test_82_window_and_subquery_only_in_order_by(act: Action):
    # The window ranks the surviving groups, not the underlying sales.
    score = """
        (select max(i.amount) from gs_sales i
         where i.region is not distinct from s.region and i.dept is not distinct from s.dept)
    """
    totals = _ordinary_groups(
        (0, 1, 2, 3), 'count(*) as n, sum(s.qty) filter (where s.fiscal_year = 2024) as units',
    )
    reference = f"""
        select s.region, s.dept, s.gid, s.n
        from ({totals}) s
        where s.n > 1 or s.gid <> 0
        order by dense_rank() over (
                     partition by s.gid order by {score} desc nulls last, s.units desc nulls last
                 ), s.gid, s.region, s.dept
        rows 2 to 9
    """
    _assert_rows(
        act, 'The hidden ranking expression must see both grouped keys and the filtered sum',
        f"""
        select s.region, s.dept, grouping_id(s.region, s.dept), count(*)
        from gs_sales s
        group by cube(s.region, s.dept)
        having count(*) > 1 or grouping_id(s.region, s.dept) <> 0
        order by dense_rank() over (
                     partition by grouping_id(s.region, s.dept)
                     order by {score} desc nulls last,
                              sum(s.qty) filter (where s.fiscal_year = 2024) desc nulls last
                 ), 3, 1, 2
        rows 2 to 9
        """,
        _fetch_rows(act, reference),
    )


@pytest.mark.version('>=6.0')
def test_83_correlated_rollup_as_sort_key(act: Action):
    # The inner GROUPING belongs to the subquery. Only the outer key is correlated.
    sql = """
        select upper(coalesce(s.region, 'OTHER')), count(*)
        from gs_sales s
        group by rollup(upper(coalesce(s.region, 'OTHER')))
        order by (select first 1 count(*)
                  from gs_sales i
                  where upper(coalesce(i.region, 'OTHER')) = upper(coalesce(s.region, 'OTHER'))
                    and i.fiscal_year = ?
                  group by rollup(i.dept)
                  having grouping(i.dept) = 0
                  order by count(*) desc, i.dept) desc nulls last,
                 sum(s.amount) filter (where s.fiscal_year = 2024) desc, 1
    """
    with act.db.connect() as con:
        cur = con.cursor()
        with cur.prepare(sql) as stmt:
            cur.execute(stmt, (2024,))
            assert cur.fetchall() == [('NORTH', 4), ('SOUTH', 3), ('EAST', 2), ('OTHER', 1), (None, 10)]
            cur.execute(stmt, (2025,))
            assert cur.fetchall() == [('NORTH', 4), ('SOUTH', 3), (None, 10), ('EAST', 2), ('OTHER', 1)]


@pytest.mark.version('>=6.0')
@pytest.mark.parametrize('group_by, masks', _SALES_GROUPS)
def test_84_outer_aggregates_in_nested_sort_keys(act: Action, group_by: str, masks: tuple):
    # SUM and AVG inside the subqueries belong to the outer group. Only the keys
    # and row count are projected, so neither aggregate can rely on a SELECT slot.
    totals = _ordinary_groups(
        masks, 'count(*) as n, sum(s.amount) as total, avg(s.qty) as mean_qty, max(s.amount) as largest',
    )
    sort_key = """
        (select first 1 i.product from gs_sales i
         where i.region is not distinct from s.region
         order by abs(i.amount - {total}), i.id) desc nulls last,
        case when exists (select 1 from gs_sales x
                          where x.dept is not distinct from s.dept and x.qty > {mean})
             then {largest} else -{total} end,
        3, 1 nulls first, 2 nulls first
    """
    reference = sort_key.format(total='s.total', mean='s.mean_qty', largest='s.largest')
    grouped = sort_key.format(total='sum(s.amount)', mean='avg(s.qty)', largest='max(s.amount)')
    _assert_rows(
        act, 'Inner ORDER BY and EXISTS use the aggregates of the current grouping set',
        f"""
        select s.region, s.dept, grouping_id(s.region, s.dept), count(*)
        from gs_sales s group by {group_by} order by {grouped}
        """,
        _fetch_rows(act, f'select s.region, s.dept, s.gid, s.n from ({totals}) s order by {reference}'),
    )


@pytest.mark.version('>=6.0')
def test_85_filtered_case_with_subqueries_only_in_order_by(act: Action):
    # Both correlations use the original sale, including at the grand total.
    score = """
        sum(distinct case
            when s.qty > 1 then
                (select first 1 i.amount from gs_sales i
                 where i.product = s.product and i.id <> s.id
                 order by abs(i.qty - s.qty), i.amount desc, i.id)
            else s.amount * s.qty
        end) filter (where exists (
            select 1 from gs_sales x where x.fiscal_year = s.fiscal_year and x.qty > s.qty
        ))
    """
    totals = _ordinary_groups((0, 1, 2, 3), f'count(*) as n, {score} as points')
    _assert_rows(
        act, 'The hidden DISTINCT sort expression is evaluated on filtered detail rows',
        f"""
        select s.region, s.dept, grouping_id(s.region, s.dept), count(*)
        from gs_sales s group by cube(s.region, s.dept)
        order by {score} desc nulls last, 3, 1, 2
        """,
        _fetch_rows(
            act, f'select region, dept, gid, n from ({totals}) t order by points desc nulls last, 3, 1, 2',
        ),
    )


@pytest.mark.version('>=6.0')
@pytest.mark.parametrize('sort_key', [
    pytest.param('{subquery}', id='scalar'),
    pytest.param('dense_rank() over (partition by grouping(s.region) order by {subquery})', id='window'),
])
def test_86_ungrouped_correlation_in_order_by(act: Action, sort_key: str):
    subquery = '(select max(i.qty) from gs_sales i where i.product = s.product)'
    _assert_sql_fails(
        act,
        f"""
        select s.region, s.dept, sum(s.amount) from gs_sales s
        group by cube(s.region, s.dept)
        order by {sort_key.format(subquery=subquery)}
        """,
        ISC_DSQL_AGG_COLUMN_ERR,
        expected_detail='ORDER BY',
    )


@pytest.mark.version('>=6.0')
def test_87_non_singleton_order_by_subquery_and_reexecution(act: Action):
    sql = """
        select s.region, grouping(s.region) from gs_sales s
        group by rollup(s.region)
        order by (select i.amount from gs_sales i
                  where i.region = s.region and (i.id <= ? or i.id in (4, 7))) nulls last,
                 2, 1 nulls first
    """
    with act.db.connect() as con:
        cur = con.cursor()
        with cur.prepare(sql) as stmt:
            # NORTH has two matches, then one, then none.
            with pytest.raises(DatabaseError) as exc_info:
                cur.execute(stmt, (2,))
                cur.fetchall()
            assert 335544652 in exc_info.value.gds_codes  # isc_sing_select_err
            cur.close()
            cur.execute(stmt, (1,))
            assert cur.fetchall() == [('NORTH', 0), ('EAST', 0), ('SOUTH', 0), (None, 0), (None, 1)]
            cur.execute(stmt, (0,))
            assert cur.fetchall() == [('EAST', 0), ('SOUTH', 0), (None, 0), ('NORTH', 0), (None, 1)]


@pytest.mark.version('>=6.0')
def test_88_distinct_overflow_and_empty_input(act: Action):
    sql = """
        select grouping_id(region, dept), count(distinct product),
               sum(distinct case when id = 1 then cast('170141183460469231731687303715884105727' as int128)
                                 else cast(id as int128) end)
        from gs_sales where id >= ?
        group by all grouping sets ((region, dept), (dept), (), ())
        order by 1
    """
    with act.db.connect() as con:
        cur = con.cursor()
        with cur.prepare(sql) as stmt:
            with pytest.raises(DatabaseError) as exc_info:
                cur.execute(stmt, (1,))
                cur.fetchall()
            assert 335544779 in exc_info.value.gds_codes  # isc_exception_integer_overflow
            cur.close()
            cur.execute(stmt, (10,))
            assert cur.fetchall() == [(0, 1, 10), (2, 1, 10), (3, 1, 10), (3, 1, 10)]
            cur.execute(stmt, (11,))
            assert cur.fetchall() == [(3, 0, None), (3, 0, None)]


@pytest.mark.version('>=6.0')
def test_89_volatile_distinct_argument(act: Action):
    with act.db.connect() as con:
        con.execute_immediate('create sequence gs_visits')
        con.commit()
        cur = con.cursor()
        cur.execute("""
            select count(distinct next value for gs_visits) filter (where fiscal_year = 2025)
            from gs_sales group by cube(region, dept)
        """)
        # Each of the two matching sales must advance the sequence in each of the four sets.
        assert sum(row[0] for row in cur) == 8
        cur.execute('select gen_id(gs_visits, 0) from rdb$database')
        assert cur.fetchone() == (8,)


@pytest.mark.version('>=6.0')
def test_90_large_groups_with_and_without_index_order(act: Action):
    # Revisit the same key pairs with different values and unequal group sizes.
    # Wide DISTINCT arguments also exercise external storage with a small TempCacheLimit.
    with act.db.connect() as con:
        con.execute_immediate('create table gs_bins (k integer, d integer, v integer)')
        con.commit()
        con.execute_immediate("""
            execute block as
                declare i integer = 0;
            begin
                while (i < 22000) do
                begin
                    insert into gs_bins values (nullif(mod(:i, 1009), 0), mod(:i, 7), mod(:i, 521));
                    i = i + 1;
                end
            end
        """)
        con.commit()
        cur = con.cursor()

        def verify(aggregates, grouping, masks, access):
            cur.execute(_ordinary_groups(masks, aggregates, 'gs_bins', ('k', 'd')))
            expected = Counter(cur.fetchall())
            metadata = cur.description[3:]
            sql = f"""
                select s.k, s.d, grouping_id(s.k, s.d), {aggregates}
                from gs_bins s group by {grouping} {access}
            """
            with cur.prepare(sql) as stmt:
                cur.execute(stmt)
                assert cur.fetchone() is not None
                cur.close()
                cur.execute(stmt)
                assert cur.description[3:] == metadata
                assert Counter(cur.fetchall()) == expected, (grouping, access)

        ordinary = 'count(*), sum(v), avg(v), min(v), max(v), avg(v) filter (where v < 50)'
        distinct = """
            count(distinct cast(v as varchar(120))), sum(distinct cast(v as bigint) * 4294967296),
            avg(distinct v) filter (where v < 50), sum(v)
        """
        sets = 'all grouping sets ((s.k, s.d), (s.k), (s.d), (), (s.d), ())'
        masks = (0, 1, 2, 3, 2, 3)
        verify(ordinary, sets, masks, '')
        verify(distinct, sets, masks, '')
        con.execute_immediate('create index gs_bins_kd on gs_bins(k, d)')
        con.commit()
        for access in ('plan (s natural)', 'plan (s order gs_bins_kd)'):
            verify(ordinary, sets, masks, access)
            verify(distinct, 'rollup(s.k, s.d)', (0, 1, 3), access)
            verify(distinct, 'cube(s.k, s.d)', (0, 1, 2, 3), access)


@pytest.mark.version('>=6.0')
def test_91_cube_with_4096_sets(act: Action):
    # One row in every set, with a different bit pattern for each combination of keys.
    keys = ', '.join(f'mod(id, {n})' for n in range(2, 14))
    _assert_rows(
        act, 'The full cube must not allocate a BLR context per set',
        f"""
        select grouping_id({keys}), count(distinct product), sum(amount) from gs_sales
        where id = 1 group by cube({keys}) order by 1
        """,
        [(mask, 1, 20) for mask in range(4096)],
    )
    _assert_sql_fails(
        act, f'select count(*) from gs_sales group by cube({keys}, mod(id, 14))',
        ISC_DSQL_COMMAND_ERR, expected_detail='Too many grouping sets',
    )


@pytest.mark.version('>=6.0')
def test_92_sparse_sets_with_255_keys(act: Action):
    keys = [f'(id + {n})' for n in range(255)]
    sets = ', '.join(f"({', '.join(group)})" for group in (keys, keys[1:], keys[:-1], keys[:1], keys[-1:]))
    _assert_rows(
        act, 'The first and last bits of the key mask are independent',
        f"""
        select grouping({keys[0]}), grouping({keys[-1]}), count(*)
        from gs_sales where id = 1
        group by all grouping sets ({sets}, (), ())
        order by 1, 2
        """,
        [(0, 0, 1), (0, 1, 1), (0, 1, 1), (1, 0, 1), (1, 0, 1), (1, 1, 1), (1, 1, 1)],
    )


# The scalar subquery returns 1 for odd sale IDs and 0 for even ones.
# Its GROUPING calls are local to the inner SELECT, HAVING and ORDER BY.
_INNER_GROUPING = """
    (select first 1 grouping_id(i.region, i.dept)
     from gs_sales i where i.id = s.id
     group by cube(i.region, i.dept)
     having grouping(i.dept) = mod(s.id, 2)
     order by grouping(i.region))
"""


@pytest.mark.version('>=6.0')
@pytest.mark.parametrize('query, expected', [
    pytest.param('select sum(s.amount) from gs_sales s where {sub} = 1', [(167,)], id='where'),
    pytest.param(
        'select sum(s.amount) from gs_sales s group by {sub} order by 1',
        [(117,), (167,)], id='group-by',
    ),
    pytest.param('select sum(s.amount) filter (where {sub} = 0) from gs_sales s', [(117,)], id='filter'),
    pytest.param('select sum(s.amount * {sub}) from gs_sales s', [(167,)], id='argument'),
])
def test_93_grouping_scope_in_scalar_subquery(act: Action, query: str, expected: list):
    _assert_rows(
        act, 'Grouping restrictions belong to the current query block',
        query.format(sub=_INNER_GROUPING), expected,
    )


@pytest.mark.version('>=6.0')
@pytest.mark.parametrize('query, detail', [
    pytest.param(
        'select count(*) from gs_sales s where {sub} = grouping(s.region) group by rollup(s.region)',
        'GROUPING is not allowed in the WHERE clause', id='where',
    ),
    pytest.param(
        'select count(*) from gs_sales s group by {sub}, rollup(s.region, grouping_id(s.region))',
        'GROUPING_ID is not allowed in the GROUP BY clause', id='group-by',
    ),
    pytest.param(
        'select sum(s.qty) filter (where {sub} = grouping(s.region)) '
        'from gs_sales s group by rollup(s.region)',
        'GROUPING is not allowed in aggregate function arguments', id='filter',
    ),
    pytest.param(
        'select sum({sub} + grouping_id(s.region)) from gs_sales s group by rollup(s.region)',
        'GROUPING_ID is not allowed in aggregate function arguments', id='argument',
    ),
])
def test_94_grouping_scope_restored_after_subquery(act: Action, query: str, detail: str):
    _assert_sql_fails(act, query.format(sub=_INNER_GROUPING), ISC_DSQL_COMMAND_ERR, expected_detail=detail)


@pytest.mark.version('>=6.0')
@pytest.mark.parametrize('group_by, masks', [
    pytest.param('cube(s.region, s.dept)', (0, 1, 2, 3), id='cube'),
    pytest.param(
        'all grouping sets ((s.region, s.dept), (s.dept), (s.region), (s.dept), (), ())',
        (0, 2, 1, 2, 3, 3), id='repeated-sets',
    ),
])
@pytest.mark.parametrize('aggregates, empty', [
    pytest.param(
        'count(distinct s.qty), sum(distinct s.qty) filter (where s.fiscal_year = 2024)',
        (0, None), id='distinct-only',
    ),
    pytest.param('count(*), sum(cast(s.amount as double precision) / 4)', (0, None), id='double'),
    pytest.param(
        'sum(s.amount), count(distinct s.product), avg(distinct s.qty)', (None, 0, None), id='mixed',
    ),
])
def test_95_forced_index_order_and_reopen(
    act: Action, group_by: str, masks: tuple, aggregates: str, empty: tuple,
):
    with act.db.connect() as con:
        con.execute_immediate('create index gs_region_dept on gs_sales(region, dept)')
        con.commit()
        cur = con.cursor()
        cur.execute(_ordinary_groups(masks, aggregates))
        expected = Counter(cur.fetchall())
        metadata = cur.description[3:]
        for access in ('natural', 'order gs_region_dept'):
            sql = f"""
                select s.region, s.dept, grouping_id(s.region, s.dept), {aggregates}
                from gs_sales s where s.id >= ? group by {group_by} plan (s {access})
            """
            with cur.prepare(sql) as stmt:
                cur.execute(stmt, (1,))
                assert cur.fetchone() is not None
                cur.close()
                # Only the empty sets survive, each with a fresh aggregate state.
                cur.execute(stmt, (11,))
                assert cur.fetchall() == [(None, None, 3, *empty)] * masks.count(3)
                cur.execute(stmt, (1,))
                assert cur.description[3:] == metadata
                assert Counter(cur.fetchall()) == expected, access


@pytest.mark.version('>=6.0')
def test_96_cube_distinct_incompatible_index(act: Action):
    with act.db.connect() as con:
        con.execute_immediate('create index gs_prod on gs_sales(product)')
        con.commit()
        with pytest.raises(DatabaseError) as exc_info:
            con.cursor().prepare("""
                select count(distinct qty) from gs_sales
                group by cube(region, dept) plan (gs_sales order gs_prod)
            """)
        assert 335544642 in exc_info.value.gds_codes  # isc_index_unused


@pytest.mark.version('>=6.0')
def test_97_distinct_sets_limit_before_deduplication(act: Action):
    # Every non-empty subset of the twelve positions has the same grouping key.
    keys = ', '.join(['region'] * 12)
    sql = """
        select grouping(region), count(*), count(distinct qty)
        from gs_sales where region = 'NORTH' group by {quantifier} cube({keys})
    """
    assert Counter(_fetch_rows(act, sql.format(quantifier='all', keys=keys))) == {
        (0, 4, 3): 4095, (1, 4, 3): 1,
    }
    assert Counter(_fetch_rows(act, sql.format(quantifier='distinct', keys=keys))) == {
        (0, 4, 3): 1, (1, 4, 3): 1,
    }
    _assert_sql_fails(
        act, sql.format(quantifier='distinct', keys=keys + ', region'),
        ISC_DSQL_COMMAND_ERR, expected_detail='Too many grouping sets',
    )


@pytest.mark.version('>=6.0')
def test_98_nullable_unique_key_in_grouped_join(act: Action):
    with act.db.connect() as con:
        con.execute_immediate('create table gs_keys (u integer unique, d varchar(10), qty integer)')
        con.commit()
        con.execute_immediate("""
            insert into gs_keys select iif(id <= 3, id, null), dept, qty from gs_sales
        """)
        con.commit()
        cur = con.cursor()
        # The UNIQUE index permits seven real NULLs. Join their detail groups
        # and subtotals as well as the NULLs introduced by grouping.
        query = """
            select k.qty, g.u, g.d, g.gid, g.n, g.total
            from gs_keys k join ({}) g on k.u is not distinct from g.u
        """
        aggregates = 'count(*) as n, sum(qty) as total'
        cur.execute(query.format(_ordinary_groups((0, 1, 2, 3), aggregates, 'gs_keys', ('u', 'd'))))
        expected = Counter(cur.fetchall())
        cur.execute(query.format(f"""
            select u, d, grouping_id(u, d) as gid, {aggregates} from gs_keys group by cube(u, d)
        """))
        assert Counter(cur.fetchall()) == expected


@pytest.mark.version('>=6.0')
@pytest.mark.parametrize('group_by', ['rollup(a, b)', 'cube(a, b)'])
def test_99_floating_point_subtotals(act: Action, group_by: str):
    # Adding 1 to 1e16 can lose the unit. SQL does not prescribe the order
    # of accumulation, so check both valid sums and the corresponding mean.
    rows = _fetch_rows(act, f"""
        with t (a, b, v) as (
            select 1, 1, 1e16 from rdb$database
            union all select 1, 3, -1e16 from rdb$database
            union all select 1, 2, 1e0 from rdb$database
        )
        select grouping_id(a, b), b, sum(v), avg(v), count(*) from t
        group by {group_by} order by 1, 2
    """)
    assert len(rows) == (8 if group_by.startswith('cube') else 5)
    detail = [(1, 1e16, 1e16, 1), (2, 1.0, 1.0, 1), (3, -1e16, -1e16, 1)]
    assert [row[1:] for row in rows if row[0] == 0] == detail
    if group_by.startswith('cube'):
        assert [row[1:] for row in rows if row[0] == 2] == detail
    totals = [row for row in rows if row[0] in (1, 3)]
    assert [(gid, b, n) for gid, b, _, _, n in totals] == [(1, None, 3), (3, None, 3)]
    for _, _, total, mean, n in totals:
        assert total in (0.0, 1.0)
        assert mean == pytest.approx(total / n)


@pytest.mark.version('>=6.0')
@pytest.mark.parametrize('group_by, window', [
    pytest.param('group by fiscal_year', '', id='ordinary'),
    pytest.param('group by rollup(fiscal_year)', '', id='rollup'),
    pytest.param('group by cube(fiscal_year, region)', '', id='cube'),
    pytest.param('', 'over (partition by fiscal_year order by id rows unbounded preceding)', id='window'),
])
def test_100_custom_aggregate_finish_error_and_reuse(act: Action, group_by: str, window: str):
    with act.db.connect() as con:
        con.execute_immediate("create exception gs_bad_finish 'Aggregate cleanup failed'")
        con.execute_immediate('create sequence gs_started')
        con.execute_immediate('create sequence gs_finished')
        con.commit()
        con.execute_immediate("""
            create aggregate function gs_total(v integer, fail_flag integer) returns bigint
            as
                declare total bigint = 0;
                declare fail_group integer;
                declare visits bigint;
            begin
                on start do visits = next value for gs_started;
                on accumulate do
                begin
                    total = total + v;
                    fail_group = fail_flag;
                end
                on group do return total;
                on finish do
                begin
                    visits = next value for gs_finished;
                    if (fail_group = 1) then exception gs_bad_finish;
                end
            end
        """)
        con.commit()
        cur = con.cursor()

        # Sequence changes survive a failed statement. The second aggregate
        # must still be finalized when the first one raises an exception.
        def check_cleanup():
            cur.execute('select gen_id(gs_started, 0), gen_id(gs_finished, 0) from rdb$database')
            started, finished = cur.fetchone()
            assert started >= 2
            assert started == finished

        cur.execute(f'select sum(qty) {window}, sum(amount) {window} from gs_sales {group_by}')
        expected = Counter(cur.fetchall())
        sql = f"""
            select gs_total(qty, ?) {window}, gs_total(amount, 0) {window}
            from gs_sales {group_by}
        """
        with cur.prepare(sql) as stmt:
            with pytest.raises(DatabaseError) as exc_info:
                cur.execute(stmt, (1,))
                cur.fetchall()
            assert 335544517 in exc_info.value.gds_codes  # isc_except
            assert 'GS_BAD_FINISH' in str(exc_info.value)
            cur.close()
            check_cleanup()
            cur.execute(stmt, (0,))
            assert Counter(cur.fetchall()) == expected
            check_cleanup()


@pytest.mark.version('>=6.0')
def test_101_window_over_repeated_distinct_subtotals(act: Action):
    # Repeated subtotals are peers in the RANGE frame and must both contribute.
    masks = (0, 1, 1, 2, 3, 3)
    aggregates = """
        count(distinct s.product) as products,
        sum(distinct s.qty) filter (where s.fiscal_year = 2024) as units
    """
    frame = """
        partition by {gid} order by region nulls first, dept nulls first
        range between unbounded preceding and current row
    """
    reference = f"""
        select region, dept, gid, products, units,
               sum(products) over ({frame.format(gid='gid')}),
               sum(units) over (partition by gid)
        from ({_ordinary_groups(masks, aggregates)}) g
        order by 3, 1, 2
    """
    _assert_rows(
        act, 'Window frames contain every copy of each grouped row',
        f"""
        select region, dept, grouping_id(region, dept), {aggregates},
               sum(count(distinct product)) over ({frame.format(gid='grouping_id(region, dept)')}),
               sum(sum(distinct qty) filter (where fiscal_year = 2024))
                   over (partition by grouping_id(region, dept))
        from gs_sales s
        group by all grouping sets ((region, dept), (region), (region), (dept), (), ())
        order by 3, 1, 2
        """,
        _fetch_rows(act, reference),
    )


def _output_names(act: Action, sql: str):
    # Cursor.description exposes only the display name. SQLDA reports both
    # the original field name and the alias, even when one of them is empty.
    act.isql(input=f'set sqlda_display on;\nset planonly on;\n{sql};')
    return [
        (name.strip(), alias.strip())
        for name, alias in re.findall(r'^\s*:\s*name:(.*?)alias:(.*)$', act.stdout, re.MULTILINE)
    ]


@pytest.mark.version('>=6.0')
@pytest.mark.parametrize('group_by', [
    'rollup({keys})',
    'cube({keys})',
    'grouping sets (({keys}), ())',
], ids=['rollup', 'cube', 'grouping-sets'])
def test_102_grouping_key_output_names(act: Action, group_by: str):
    keys = """
        amount + 0, mod(qty, 2), abs(amount), cast(qty as bigint),
        coalesce(dept, 'unknown'), case when amount >= 40 then 1 else 0 end
    """
    # The same key can also be projected under a different, quoted alias.
    sql = f"""
        select {keys}, amount + 0 as "Gross amount", mod(qty, 2) as parity, sum(amount) as total
        from gs_sales
        group by {group_by.format(keys=keys)}
    """
    assert _output_names(act, sql) == [
        ('ADD', 'ADD'), ('MOD', 'MOD'), ('ABS', 'ABS'), ('CAST', 'CAST'),
        ('COALESCE', 'COALESCE'), ('CASE', 'CASE'),
        ('ADD', 'Gross amount'), ('MOD', 'PARITY'), ('SUM', 'TOTAL'),
    ]


@pytest.mark.version('>=6.0')
@pytest.mark.parametrize('first, second', [
    ('GROUPING', 'GROUPING_ID'),
    ('GROUPING_ID', 'GROUPING'),
])
@pytest.mark.parametrize('window', [False, True], ids=['plain', 'window'])
def test_103_shared_grouping_output_names(act: Action, first: str, second: str, window: bool):
    # Identical arguments allow a shared calculation. Each occurrence must
    # retain its own function name, including through a window mapping.
    extra = ', row_number() over (order by sum(amount)) as rn' if window else ''
    sql = f"""
        select {first}(region), {second}(region),
               {first}(region, dept) as m1, {second}(region, dept) as m2 {extra}
        from gs_sales
        group by rollup(region, dept)
    """
    expected = [(first, first), (second, second), (first, 'M1'), (second, 'M2')]
    if window:
        expected.append(('ROW_NUMBER', 'RN'))
    assert _output_names(act, sql) == expected


@pytest.mark.version('>=6.0')
def test_104_grouping_output_names_in_union(act: Action):
    # The first branch supplies the output names, including the names under aliases.
    sql = """
        select amount + 0, mod(qty, 2) as bucket, grouping(amount + 0) as g, grouping_id(amount + 0)
        from gs_sales group by rollup(1, 2)
        union all
        select amount + 0 as x, mod(qty, 2) as y, grouping_id(amount + 0), grouping(amount + 0)
        from gs_sales group by cube(1, 2)
    """
    assert _output_names(act, sql) == [
        ('ADD', 'ADD'), ('MOD', 'BUCKET'), ('GROUPING', 'G'), ('GROUPING_ID', 'GROUPING_ID'),
    ]


@pytest.mark.version('>=6.0')
def test_105_grouping_output_names_in_cte(act: Action):
    sql = """
        with grouped as (
            select mod(qty, 2) as bucket, grouping_id(mod(qty, 2)) as mask, grouping(mod(qty, 2)) as g
            from gs_sales group by grouping sets ((bucket), ())
        )
        select distinct bucket, mask as "Group mask", g from grouped
    """
    assert _output_names(act, sql) == [
        ('MOD', 'BUCKET'), ('GROUPING_ID', 'Group mask'), ('GROUPING', 'G'),
    ]
