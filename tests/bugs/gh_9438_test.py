#coding:utf-8

"""
ID:          issue-9438
ISSUE:       https://github.com/FirebirdSQL/firebird/issues/9438
TITLE:       Index lookup misses rows when the search value has more decimal places than the column
DESCRIPTION:
    An index on a NUMERIC/DECIMAL column stored as INT64 or INT128 keys the search value at the
    column's scale, rounding it. With a strict comparison the lookup then skipped the key it was
    rounded to: on a NUMERIC(18,1) column holding 0 and 1, "v < 0.01" was looked up as "v < 0.0"
    and found nothing, although 0 < 0.01. Same for ">" and for strings, DOUBLE and DECFLOAT values
    on a scale 0 column, for INTEGER columns, which are keyed as doubles, and for a DECFLOAT value
    on a DOUBLE PRECISION column. Under an OR the optimizer copied the index segment without
    the column's scale, so even an equality there was keyed at the value's own scale and missed
    rows. An INT128 value finer than scale -18 against a BIGINT column was keyed at its own scale
    and clamped to the end of the key range, and against a column keyed as doubles it became a
    double other than the column value's: both missed rows even on an equality. Every count below is
    what the natural plan gives; each query must use the index. Values that convert exactly, "<=",
    values rounded away from the range, and a CHAR join into a BIGINT key are controls, and a value
    that converts exactly must still read only the keys inside the range.
NOTES:
    Confirmed bug on 6.0.0.2561-52d10d4ff8: every count except the controls was one row short.
    Checked on 6.0.0.2561 with the fix.
    The expected output pins all 31 plans on purpose: a count only means something if its query
    uses the index. An unrelated optimizer change that alters one of these plans fails the test,
    and the plan here then needs updating.
"""

import pytest
from firebird.qa import *

db = db_factory()

test_script = """
    set list on;
    create table c1 (v numeric(18,1)); create index c1_v on c1 (v);
    create table c2 (v numeric(18,2)); create descending index c2_v on c2 (v);
    create table h1 (v numeric(38,1)); create index h1_v on h1 (v);
    create table bg (v bigint); create index bg_v on bg (v);
    create table ba (b integer, a numeric(18,1)); create index ba_ba on ba (b, a);
    create table ix (v integer); create index ix_v on ix (v);
    create table n92 (v numeric(9,2)); create index n92_v on n92 (v);
    create table dbl (v double precision); create index dbl_v on dbl (v);
    create table pk (id bigint primary key);
    create table src (c char(10));
    create table rd (v numeric(18,1)); create index rd_v on rd (v);
    create table cl (b integer, a numeric(18,1)); create index cl_ba on cl (b, a);
    create table cd (b integer, a numeric(18,1)); create descending index cd_ba on cd (b, a);
    create table ch (b integer, a numeric(38,1)); create index ch_ba on ch (b, a);
    create table zb (v bigint); create index zb_v on zb (v);
    create table z42 (v numeric(4,2)); create index z42_v on z42 (v);
    commit;
    insert into c1 values (0); insert into c1 values (1);
    insert into c2 values (0); insert into c2 values (1);
    insert into h1 values (0); insert into h1 values (1);
    insert into bg values (0); insert into bg values (1);
    insert into ba values (1, 0); insert into ba values (1, 1);
    insert into ix values (0); insert into ix values (1);
    insert into n92 values (0); insert into n92 values (1);
    insert into dbl values (0); insert into dbl values (1);
    insert into pk values (1); insert into pk values (2);
    insert into src values ('1');
    insert into cl values (1, 0.5); insert into cl values (2, 0.5); insert into cl values (1, 0.0);
    insert into cd select b, a from cl; insert into ch select b, a from cl; insert into ch values (2, 0.0);
    insert into zb values (4); insert into zb values (5); insert into zb values (6);
    insert into z42 values (-0.08); insert into z42 values (-0.07); insert into z42 values (-0.06);
    insert into rd values (0);
    insert into rd select 1 from rdb$types rows 100;
    commit;

    set plan on;
    select count(*) as lt_finer from c1 where v < 0.01;
    select count(*) as gt_finer from c1 where v > 0.96;
    select count(*) as lt_string from c1 where v < '0.01';
    select count(*) as gt_decfloat from c1 where v > cast(0.96 as decfloat(16));
    select count(*) as lt_desc from c2 where v < 0.001;
    select count(*) as lt_int128 from h1 where v < 0.01;
    select count(*) as lt_bigint_double from bg where v < cast(0.1 as double precision);
    select count(*) as lt_compound from ba where b = 1 and a < 0.01;
    select count(*) as lt_in_list from ba where b in (1, 2) and a < 0.01;
    select count(*) as lt_integer_finer from ix where v < 1.00000000000000000001;
    select count(*) as gt_numeric92_decfloat from n92 where v > cast(0.9999999999999999999999 as decfloat(34));
    select count(*) as lt_double_decfloat from dbl where v < cast(1.0000000000000000000001 as decfloat(34));
    select count(*) as lt_padded_string from c1 where v < ' 0.01 ';
    select count(*) as gt_value_left from c1 where 0.96 < v;
    select count(*) as gt_int128 from h1 where v > 0.96;
    select count(*) as eq_or_string from cl where a = '0.5' and (b = 1 or b = 2);
    select count(*) as eq_or_double from cl where a = cast(0.5 as double precision) and (b = 1 or b = 2);
    select count(*) as lt_or_string from cl where a < '0.4' and (b = 1 or b = 2);
    select count(*) as eq_or_swapped from cl where a = '0.5' and (b = 2 or b = 1);
    select count(*) as eq_or_desc from cd where a = '0.5' and (b = 1 or b = 2);
    select count(*) as lt_or_int128 from ch where a < 0.51 and (b = 1 or b = 2);
    select count(*) as in_or_double from cl where (b = 1 or b = 2) and a in (cast(0.5 as double precision), 0.7);
    select count(*) as eq_bigint_int128 from zb where v = cast(5 as numeric(38,25));
    select count(*) as le_bigint_int128 from zb where v <= cast(5 as numeric(38,25));
    select count(*) as eq_numeric4_int128 from z42 where v = cast(-0.07 as numeric(38,38));
    select count(*) as ge_numeric4_int128 from z42 where v >= cast(-0.07 as numeric(38,38));
    -- controls: values rounded away from the range, a CHAR join into a BIGINT key
    select count(*) as lt_rounded_away from c1 where v < 0.96;
    select count(*) as gt_rounded_away from h1 where v > 0.04;
    select count(*) as eq_char_join from src join pk on pk.id = src.c;
    select count(*) as le_finer from c1 where v <= 0.04;
    select count(*) as lt_exact from c1 where v < 1.000;
    -- a value that converts exactly keeps its bound excluded: one index read, not 101
    set plan off;
    set term ^;
    execute block returns (idx_reads bigint) as
        declare c integer;
    begin
        select count(*) from rd where v < 1.00 into c;
        select r.mon$record_idx_reads from mon$table_stats t
            join mon$record_stats r on r.mon$stat_id = t.mon$record_stat_id
            where t.mon$stat_group = 1 and t.mon$table_name = 'RD' into idx_reads;
        suspend;
    end^
    set term ;^
"""

act = isql_act('db', test_script, substitutions = [('[ \t]+', ' ')])

expected_stdout = """
    PLAN ("PUBLIC"."C1" INDEX ("PUBLIC"."C1_V"))
    LT_FINER 1
    PLAN ("PUBLIC"."C1" INDEX ("PUBLIC"."C1_V"))
    GT_FINER 1
    PLAN ("PUBLIC"."C1" INDEX ("PUBLIC"."C1_V"))
    LT_STRING 1
    PLAN ("PUBLIC"."C1" INDEX ("PUBLIC"."C1_V"))
    GT_DECFLOAT 1
    PLAN ("PUBLIC"."C2" INDEX ("PUBLIC"."C2_V"))
    LT_DESC 1
    PLAN ("PUBLIC"."H1" INDEX ("PUBLIC"."H1_V"))
    LT_INT128 1
    PLAN ("PUBLIC"."BG" INDEX ("PUBLIC"."BG_V"))
    LT_BIGINT_DOUBLE 1
    PLAN ("PUBLIC"."BA" INDEX ("PUBLIC"."BA_BA"))
    LT_COMPOUND 1
    PLAN ("PUBLIC"."BA" INDEX ("PUBLIC"."BA_BA"))
    LT_IN_LIST 1
    PLAN ("PUBLIC"."IX" INDEX ("PUBLIC"."IX_V"))
    LT_INTEGER_FINER 2
    PLAN ("PUBLIC"."N92" INDEX ("PUBLIC"."N92_V"))
    GT_NUMERIC92_DECFLOAT 1
    PLAN ("PUBLIC"."DBL" INDEX ("PUBLIC"."DBL_V"))
    LT_DOUBLE_DECFLOAT 2
    PLAN ("PUBLIC"."C1" INDEX ("PUBLIC"."C1_V"))
    LT_PADDED_STRING 1
    PLAN ("PUBLIC"."C1" INDEX ("PUBLIC"."C1_V"))
    GT_VALUE_LEFT 1
    PLAN ("PUBLIC"."H1" INDEX ("PUBLIC"."H1_V"))
    GT_INT128 1
    PLAN ("PUBLIC"."CL" INDEX ("PUBLIC"."CL_BA", "PUBLIC"."CL_BA"))
    EQ_OR_STRING 2
    PLAN ("PUBLIC"."CL" INDEX ("PUBLIC"."CL_BA", "PUBLIC"."CL_BA"))
    EQ_OR_DOUBLE 2
    PLAN ("PUBLIC"."CL" INDEX ("PUBLIC"."CL_BA", "PUBLIC"."CL_BA"))
    LT_OR_STRING 1
    PLAN ("PUBLIC"."CL" INDEX ("PUBLIC"."CL_BA", "PUBLIC"."CL_BA"))
    EQ_OR_SWAPPED 2
    PLAN ("PUBLIC"."CD" INDEX ("PUBLIC"."CD_BA", "PUBLIC"."CD_BA"))
    EQ_OR_DESC 2
    PLAN ("PUBLIC"."CH" INDEX ("PUBLIC"."CH_BA", "PUBLIC"."CH_BA"))
    LT_OR_INT128 4
    PLAN ("PUBLIC"."CL" INDEX ("PUBLIC"."CL_BA", "PUBLIC"."CL_BA"))
    IN_OR_DOUBLE 2
    PLAN ("PUBLIC"."ZB" INDEX ("PUBLIC"."ZB_V"))
    EQ_BIGINT_INT128 1
    PLAN ("PUBLIC"."ZB" INDEX ("PUBLIC"."ZB_V"))
    LE_BIGINT_INT128 2
    PLAN ("PUBLIC"."Z42" INDEX ("PUBLIC"."Z42_V"))
    EQ_NUMERIC4_INT128 1
    PLAN ("PUBLIC"."Z42" INDEX ("PUBLIC"."Z42_V"))
    GE_NUMERIC4_INT128 2
    PLAN ("PUBLIC"."C1" INDEX ("PUBLIC"."C1_V"))
    LT_ROUNDED_AWAY 1
    PLAN ("PUBLIC"."H1" INDEX ("PUBLIC"."H1_V"))
    GT_ROUNDED_AWAY 1
    PLAN JOIN ("PUBLIC"."SRC" NATURAL, "PUBLIC"."PK" INDEX ("PUBLIC"."RDB$PRIMARY1"))
    EQ_CHAR_JOIN 1
    PLAN ("PUBLIC"."C1" INDEX ("PUBLIC"."C1_V"))
    LE_FINER 1
    PLAN ("PUBLIC"."C1" INDEX ("PUBLIC"."C1_V"))
    LT_EXACT 1
    IDX_READS 1
"""

@pytest.mark.version('>=6.0')
def test_1(act: Action):
    act.expected_stdout = expected_stdout
    act.execute(combine_output = True)
    assert act.clean_stdout == act.clean_expected_stdout
