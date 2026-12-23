#coding:utf-8

"""
ID:          issue-9333-extra
ISSUE:       https://github.com/FirebirdSQL/firebird/issues/9333
TITLE:       LATERAL window correlation and MapNode::copy() shell stream remap (issue #9333 follow-up)
DESCRIPTION:
    These cases complete the coverage of the #9333 fix and do not go through the
    EXISTS / IN semi-join conversion checked by gh_9333_test.py:

      * lat_win*, lw_* - outer reference inside PARTITION BY / ORDER BY / frame of
        a window function in a LATERAL sub-query;
      * view_* - MapNode::copy(): a view containing an aggregate, a union or a window
        map is copied when it is used in a join, and the copied map must remap its
        shell stream together with the target fields.

    The LATERAL cases validate that the deep RecordSourceNode::collectStreams()
    traversal reaches the window grouping, ordering and frame expressions.

    The view_* cases additionally catch a stale shell stream in the copied maps:
    on DEV builds the shell stream invariant is verified by fb_assert, so these
    cases fail on Debug builds if MapNode::copy() does not remap it.
NOTES:
    [27.11.2026] dimitr
    Expected values were derived independently from the optimizer behaviour:
      * `lat_win` / `lat_win_part` = 250 = 60 (offset 0) + 90 (offset 1) + 100 (offset 2),
        where offsets come from table OFFS; `lat_win_gt` = 5 rows with frame sum > 30;
      * `lw_partonly` / `lw_ordonly` = 540, `lw_partord` = 300 and `lw_rows1` = 270;
      * `lat_rows` is the control case and returns 9 on both builds.
    Confirmed WRONG on un-patched master (6.0.0.2516, commit 1982b968a4):
      * lat_win and lat_win_gt raised SQLSTATE 42000 "Invalid PRECEDING or FOLLOWING
        offset in window function: cannot be negative";
      * lat_win_part, lw_partonly, lw_ordonly, lw_partord and lw_rows1 raised
        SQLSTATE 22000 "no current record for fetch operation".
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
    recreate table num (id integer not null constraint pk_num primary key, x integer not null);
    recreate table offs (id integer not null constraint pk_offs primary key,
                         x integer not null, k integer not null);
    alter table child add constraint fk_child_src foreign key (src_id) references src(id);

    -- X = 1 for the first two rows, this flag is used to make the view data selective.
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

    insert into num (id, x) values (1, 10);
    insert into num (id, x) values (2, 20);
    insert into num (id, x) values (3, 30);

    -- offsets and partitions for window functions in LATERAL sub-queries:
    insert into offs (id, x, k) values (1, 0, 1);
    insert into offs (id, x, k) values (2, 1, 1);
    insert into offs (id, x, k) values (3, 2, 2);

    -- views with aggregate / union / window maps: using them in a join copies
    -- their RSE, so that the maps of the view are copied together with the
    -- targets (see MapNode::copy() and the shell stream remap)
    recreate view v_agg as select id, sum(x) as s from src group by id;
    recreate view v_uni as select id from src union all select id from child;
    recreate view v_win as select id, sum(x) over (order by id) as s from src;
    commit;
"""

db = db_factory(init=init_script)

test_script = """
    set heading off;
    set count off;

    ---------------------------------------------------------------------------
    -- Outer reference inside PARTITION BY / ORDER BY / frame of a window function
    -- in a LATERAL sub-query. Un-patched engine raised an error on every query here.
    -- NUM has 3 rows (10, 20, 30); OFFS provides offsets 0, 1 and 2.
    ---------------------------------------------------------------------------

    -- control: LATERAL must produce 3 * 3 = 9 rows
    select 'lat_rows' as case_name, count(*) as v
    from offs
    cross join lateral (select num.id from num) l;

    -- frame offset from the outer query: 60 + 90 + 100 = 250
    select 'lat_win' as case_name, sum(l.s) as v
    from offs
    cross join lateral (select sum(num.x) over (order by num.id
                                                rows between offs.x preceding and current row) as s
                        from num) l;

    -- the same, with PARTITION BY from the outer query
    select 'lat_win_part' as case_name, sum(l.s) as v
    from offs
    cross join lateral (select sum(num.x) over (partition by offs.k order by num.id
                                                rows between offs.x preceding and current row) as s
                        from num) l;

    -- both frame bounds depend on the outer query: 5 rows with frame sum > 30
    select 'lat_win_gt' as case_name, count(*) as v
    from offs
    cross join lateral (select sum(num.x) over (order by num.id
                                                rows between offs.x preceding and offs.x following) as s
                        from num) l
    where l.s > 30;

    -- PARTITION BY / ORDER BY from the outer query, without a frame:
    -- 3 * (10+20+30) = 180 for a partition, 3 * 180 = 540 in total
    select 'lw_partonly' as case_name, sum(l.s) as v
    from offs
    cross join lateral (select sum(num.x) over (partition by offs.k) as s from num) l;

    select 'lw_ordonly' as case_name, sum(l.s) as v
    from offs
    cross join lateral (select sum(num.x) over (order by offs.x) as s from num) l;

    -- cumulative sums 10, 30, 60 for every row of OFFS: 3 * 100 = 300
    select 'lw_partord' as case_name, sum(l.s) as v
    from offs
    cross join lateral (select sum(num.x) over (partition by offs.k order by num.id) as s from num) l;

    -- frame of two rows over tied ORDER BY (10, 10+20, 20+30) for every row of OFFS: 3 * 90 = 270
    select 'lw_rows1' as case_name, sum(l.s) as v
    from offs
    cross join lateral (select sum(num.x) over (order by offs.x
                                                rows between 1 preceding and current row) as s
                        from num) l;

    ---------------------------------------------------------------------------
    -- MapNode::copy() remap: aggregate / union / window views in joins.
    -- A view's RSE is copied when the view is used in a join, so every map
    -- inside it has to remap its shell stream together with the target fields.
    ---------------------------------------------------------------------------

    -- aggregate view joined with a table: 4 rows, sum = 1 + 1 + 0 + 0 = 2
    select 'view_agg_join' as case_name, count(*) as cnt, sum(a.s) as v
    from src t
    join v_agg a on a.id = t.id;

    -- two copies of the same aggregate view: 4 rows, sum = 2
    select 'view_agg_two_copies' as case_name, count(*) as cnt, sum(a.s) as v
    from v_agg a
    join v_agg b on b.id = a.id;

    -- union view joined with a table: 8 rows (2 matches for each SRC id)
    select 'view_union_join' as case_name, count(*) as cnt
    from src t
    join v_uni u on u.id = t.id;

    -- window view joined with a table: running sums 1, 2, 2, 2 -> sum = 7
    select 'view_window_join' as case_name, count(*) as cnt, sum(w.s) as v
    from src t
    join v_win w on w.id = t.id;
"""

act = isql_act('db', test_script, substitutions=[('[ \t]+', ' ')])

expected_stdout = """
    lat_rows 9
    lat_win 250
    lat_win_part 250
    lat_win_gt 5
    lw_partonly 540
    lw_ordonly 540
    lw_partord 300
    lw_rows1 270
    view_agg_join 4 2
    view_agg_two_copies 4 2
    view_union_join 8
    view_window_join 4 7
"""

@pytest.mark.version('>=6.0')
def test_1(act: Action):
    act.expected_stdout = expected_stdout
    act.execute(combine_output = True)
    assert act.clean_stdout == act.clean_expected_stdout
