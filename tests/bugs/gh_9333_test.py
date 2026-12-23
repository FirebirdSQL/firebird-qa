#coding:utf-8

"""
ID:          issue-9333
ISSUE:       https://github.com/FirebirdSQL/firebird/issues/9333
TITLE:       Wrong result when correlation of a subquery is "hidden" in a derived table, window frame, UNION or WITHIN GROUP sort
DESCRIPTION:
    The optimizer converts a correlated EXISTS / IN sub-query into a semi-join (and applies
    several other transformations) only when it can see *every* stream that the inner query
    depends on. That information is gathered by RecordSourceNode::collectStreams(), which
    historically did NOT descend into:
      * derived tables, i.e. into SortNode / MapNode that wrap the select of a derived table;
      * window frame offsets (the second frame bound, `frame2`);
      * WITHIN GROUP (ORDER BY ...) sort of an ordered-set aggregate;
      * branches of a UNION that is used as a derived table.
    When the outer reference appeared only in one of those places, the engine "did not see"
    it, treated the inner query as non-correlated and reused its result for all outer rows.
    That led to a wrong plan and, as a rule, to a wrong result or to a runtime error.

    This file checks the semi-join related shapes, i.e. the queries that run through
    findPossibleJoins() / RseNode::collectStreams():
      * form1_plain_agg / form2_derived / form3_in_derived - original issue #9333:
        outer reference inside COUNT(*) which reads a derived table;
      * hidden_eq1 / hidden_eq2 - outer reference used in an equality, with and without
        a derived table between the aggregate and the outer column;
      * agg_in_derived_expr / agg_derived_filter - outer reference inside an aggregate
        that reads a derived table, including the MIN/MAX index optimization shape;
      * frame2 - outer reference ONLY in the second offset of a window frame;
      * union_derived - outer reference inside one branch of a UNION-based derived table;
      * within_group_sort - outer reference ONLY inside WITHIN GROUP (ORDER BY ...).
    LATERAL window correlation and MapNode::copy() shell stream remapping are covered
    separately by gh_9333_extra_test.py.
NOTES:
    [27.11.2026] dimitr
    Expected values were derived independently from the optimizer behaviour:
      * every "form*" case is compared with `control_plain_join` (same predicate written
        without a sub-query) and must return the same number of rows;
      * `frame2` must return 6: rows of CHILD whose SRC_ID is 2, 3 or 4 (8 rows minus the
        2 rows with SRC_ID = 1), because the window frame offset depends on CHILD.SRC_ID;
      * `within_group_sort` must return 2: PERCENTILE_CONT(0.5) of (1 - SRC_ID, 2 - SRC_ID)
        is positive only for SRC_ID = 1, i.e. for CHILD rows 1 and 2.
    Control case (`control_plain_join`) returns the same value on both builds, i.e. the
    difference is caused by the sub-queries, not by the data.
    Confirmed WRONG on un-patched master (6.0.0.2516, commit 1982b968a4):
      * form1_plain_agg, form2_derived, form3_in_derived, hidden_eq1, hidden_eq2
        and union_derived returned 8 instead of 4;
      * agg_in_derived_expr and agg_derived_filter returned 8 instead of 4;
      * the query that lists CHILD rows returned all 8 rows instead of 4;
      * frame2 returned 0 instead of 6;
      * within_group_sort returned 8 instead of 2.
    Checked on master with deep RecordSourceNode::collectStreams() (issue #9333 fix).
    [29.11.2026] pzotov
    Checked on 6.0.0.2522-11d79a7.
"""

import pytest
from firebird.qa import *

init_script = """
    recreate table src (id integer not null constraint pk_src primary key, x integer not null);
    recreate table child (id integer not null constraint pk_child primary key,
                          src_id integer not null, k integer not null);
    recreate table ref1 (id integer not null constraint pk_ref1 primary key, k integer not null);
    recreate table ref2 (id integer not null constraint pk_ref2 primary key, k integer not null);
    alter table child add constraint fk_child_src foreign key (src_id) references src(id);

    -- X = 1 for the first two rows, this flag is used to make a correlated predicate selective.
    insert into src (id, x) values (1, 1);
    insert into src (id, x) values (2, 1);
    insert into src (id, x) values (3, 0);
    insert into src (id, x) values (4, 0);

    -- two CHILD rows for every SRC row, all of them have the same K:
    insert into child (id, src_id, k) values (1, 1, 10);
    insert into child (id, src_id, k) values (2, 1, 10);
    insert into child (id, src_id, k) values (3, 2, 10);
    insert into child (id, src_id, k) values (4, 2, 10);
    insert into child (id, src_id, k) values (5, 3, 10);
    insert into child (id, src_id, k) values (6, 3, 10);
    insert into child (id, src_id, k) values (7, 4, 10);
    insert into child (id, src_id, k) values (8, 4, 10);

    insert into ref1 (id, k) values (1, 10);
    insert into ref2 (id, k) values (1, 10);
    insert into ref2 (id, k) values (2, 10);
    commit;
"""

db = db_factory(init=init_script)

test_script = """
    set heading off;
    set count off;

    ---------------------------------------------------------------------------
    -- Issue #9333 itself: outer reference (CHILD.SRC_ID) inside an aggregate
    -- that reads a derived table. All three forms must agree with the control
    -- query which has exactly the same meaning but is written without subqueries.
    ---------------------------------------------------------------------------

    -- control: 4 rows (CHILD rows 1..4 belong to SRC rows with X = 1)
    select 'control_plain_join' as case_name, count(*) as cnt
    from src
    join child on child.src_id = src.id
    join ref1 on ref1.k = child.k
    where src.x = 1;

    -- form 1: outer reference in a plain correlated aggregate
    select 'form1_plain_agg' as case_name, count(*) as cnt
    from src
    join child on child.src_id = src.id
    where exists (select 1 from ref1 where ref1.k = child.k
      and 0 < (select count(*) from src s2 where s2.id = child.src_id and s2.x = 1));

    -- form 2: the same, but the outer reference is hidden behind a derived table
    select 'form2_derived' as case_name, count(*) as cnt
    from src
    join child on child.src_id = src.id
    where exists (select 1 from ref1 where ref1.k = child.k
      and 0 < (select count(*) from (select 1 as one from src s2
                                     where s2.id = child.src_id and s2.x = 1) t));

    -- form 3: IN-list with the same hidden correlation
    select 'form3_in_derived' as case_name, count(*) as cnt
    from src
    join child on child.src_id = src.id
    where child.k in (select ref1.k from ref1
      where 0 < (select count(*) from (select 1 as one from src s2
                                       where s2.id = child.src_id and s2.x = 1) t));

    -- the very rows that the forms above must return
    select child.id as child_id, child.src_id, src.x
    from src
    join child on child.src_id = src.id
    where exists (select 1 from ref1 where ref1.k = child.k
      and 0 < (select count(*) from (select 1 as one from src s2
                                     where s2.id = child.src_id and s2.x = 1) t))
    order by 1;

    ---------------------------------------------------------------------------
    -- Outer reference used in an equality: with and without a derived table.
    ---------------------------------------------------------------------------

    select 'hidden_eq1' as case_name, count(*) as cnt
    from src
    join child on child.src_id = src.id
    where exists (select 1 from ref2 where ref2.k = child.k
      and ref2.id = (select max(t.x) from (select s2.id as x from src s2
                                           where s2.id = child.src_id) t));

    select 'hidden_eq2' as case_name, count(*) as cnt
    from src
    join child on child.src_id = src.id
    where exists (select 1 from ref2 where ref2.k = child.k
      and ref2.id = (select max(s2.id) from src s2 where s2.id = child.src_id));

    -- aggregate argument hidden behind a derived table: MIN over the derived
    -- table is multiplied by the outer SRC.X, so only rows with SRC.X = 1 match
    select 'agg_in_derived_expr' as case_name, count(*) as cnt
    from src
    join child on child.src_id = src.id
    where exists (select 1 from ref1 where ref1.k = child.k
      and 0 < (select max(t.v) from (select min(s2.id) * src.x as v from src s2) t));

    -- MIN/MAX index optimization shape: the outer filter is inside the derived
    -- table, so the aggregate reads no rows for SRC.X = 0
    select 'agg_derived_filter' as case_name, count(*) as cnt
    from src
    join child on child.src_id = src.id
    where exists (select 1 from ref1 where ref1.k = child.k
      and 0 < (select min(t.m) from (select s2.id as m from src s2 where src.x = 1) t));

    ---------------------------------------------------------------------------
    -- Outer reference ONLY in the second offset of a window frame.
    -- Rows of CHILD with SRC_ID in (2,3,4) must remain, i.e. 6 rows.
    ---------------------------------------------------------------------------

    select 'frame2' as case_name, count(*) as cnt
    from src
    join child on child.src_id = src.id
    where exists (select 1 from ref2 where ref2.k = child.k
      and 0 < (select max(s) from (select sum(s2.x) over (order by s2.id
                                                          rows between child.src_id - 1 preceding
                                                               and current row) as s
                                   from src s2 where s2.x = 1) t) - 1);

    ---------------------------------------------------------------------------
    -- Outer reference inside one branch of a UNION-based derived table.
    ---------------------------------------------------------------------------

    select 'union_derived' as case_name, count(*) as cnt
    from src
    join child on child.src_id = src.id
    where exists (select 1 from ref1 where ref1.k = child.k
      and 0 < (select sum(t.one) from (select s2.x as one from src s2
                                        where s2.id = child.src_id
                                       union all
                                       select 0 as one from rdb$database) t));

    ---------------------------------------------------------------------------
    -- Outer reference ONLY inside WITHIN GROUP (ORDER BY ...) of an ordered-set
    -- aggregate. Median of (1,2) is 1.5, so only CHILD rows with SRC_ID = 1 and 2
    -- (two rows each) satisfy the condition: 2 rows.
    ---------------------------------------------------------------------------

    select 'within_group_sort' as case_name, count(*) as cnt
    from src
    join child on child.src_id = src.id
    where exists (select 1 from ref1 where ref1.k = child.k
      and 0 < (select v from (select percentile_cont(0.5) within group (order by s2.id - child.src_id) as v
                              from src s2 where s2.x = 1) t));
"""

act = isql_act('db', test_script, substitutions=[('[ \t]+', ' ')])

expected_stdout = """
    control_plain_join 4
    form1_plain_agg 4
    form2_derived 4
    form3_in_derived 4
    1 1 1
    2 1 1
    3 2 1
    4 2 1
    hidden_eq1 4
    hidden_eq2 4
    agg_in_derived_expr 4
    agg_derived_filter 4
    frame2 6
    union_derived 4
    within_group_sort 2
"""

@pytest.mark.version('>=6.0')
def test_1(act: Action):
    act.expected_stdout = expected_stdout
    act.execute(combine_output = True)
    assert act.clean_stdout == act.clean_expected_stdout
