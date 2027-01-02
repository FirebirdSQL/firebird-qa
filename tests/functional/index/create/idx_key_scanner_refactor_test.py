#coding:utf-8

"""
ID:          optimizer-index-key-scanner-refactor
TITLE:       Index creation and rebuild with existing data and back versions
DESCRIPTION:
    Exercise the index key scanner from FirebirdSQL/firebird#9011. Force index
    access in the read-back queries and check the specific errors raised by DDL.
    The large table spans several pointer pages at a 4 KB page size. To exercise
    parallel builds set ParallelWorkers and MaxParallelWorkers to at least 2.
"""

from concurrent.futures import ThreadPoolExecutor
from time import monotonic, sleep

import pytest
from firebird.driver import DatabaseError, Isolation, tpb
from firebird.qa import Action, db_factory, python_act

pytestmark = pytest.mark.ai

db = db_factory(page_size=4096)
act = python_act('db')

ISC_NOT_VALID = 335544347
ISC_NO_DUP = 335544349
ISC_FOREIGN_KEY = 335544466
ISC_INTEGER_DIVIDE_BY_ZERO = 335544778
ISC_FK_TARGET_MISSING = 335544838
ISC_IDX_KEY_VALUE = 335545072


def run(con, *statements):
    for sql in statements:
        con.execute_immediate(sql)
    con.commit()


def check_error(con, sql, *codes):
    with pytest.raises(DatabaseError) as exc:
        run(con, sql)
    con.rollback()
    assert set(codes).issubset(exc.value.gds_codes), (exc.value.gds_codes, str(exc.value))
    return str(exc.value)


def validate(act):
    act.gfix(switches=['-validate', '-full', '-no_update', act.db.dsn])
    assert not act.stdout.strip()


@pytest.mark.version('>=5')
def test_rebuild(act: Action):
    with act.db.connect() as con:
        run(con, 'create table t (id int not null primary key, a int, b int, name varchar(20), archived boolean)')
        run(con, "insert into t values (1, 10, 100, 'ala', false)",
                 "insert into t values (2, 20, 100, 'Ala', true)",
                 "insert into t values (3, 20, 100, 'ola', true)",
                 "insert into t values (4, 30, null, 'ewa', false)")
        run(con, 'create descending index ix_a on t(a)',
                 'create index ix_b on t(b)',
                 'create index ix_name on t computed by (upper(name))',
                 'create unique index ux_active on t(b) where archived is false')
        for name in ('ix_a', 'ix_b', 'ix_name', 'ux_active'):
            run(con, f'alter index {name} inactive')
            run(con, f'alter index {name} active')

        cur = con.cursor()
        assert cur.execute('select id from t where a=20 plan (t index(ix_a)) order by id').fetchall() == [(2,), (3,)]
        assert cur.execute('select id from t where b is null plan (t index(ix_b))').fetchall() == [(4,)]
        assert cur.execute("""
            select id from t where upper(name)='ALA' plan (t index(ix_name)) order by id
        """).fetchall() == [(1,), (2,)]
        assert cur.execute("""
            select id from t where b=100 and archived is false plan (t index(ux_active))
        """).fetchall() == [(1,)]


@pytest.mark.version('>=5')
def test_primary_key_null(act: Action):
    with act.db.connect() as con:
        run(con, 'create table t (id int not null, segment_b int)')
        run(con, 'insert into t values (1, null)', 'insert into t values (1, 2)')

        # Adding just the PK would fail the metadata check for a nullable column.
        # Set NOT NULL in the same statement so the index build sees the NULL.
        ddl = 'alter table t alter segment_b set not null, add constraint pk_t primary key (id, segment_b)'
        error = check_error(con, ddl, ISC_NOT_VALID)
        assert 'SEGMENT_B' in error and '*** null ***' in error

        run(con, 'update t set segment_b=1 where segment_b is null')
        run(con, ddl)
        assert con.cursor().execute("""
            select segment_b from t where id=1 plan (t index(pk_t)) order by segment_b
        """).fetchall() == [(1,), (2,)]


@pytest.mark.version('>=5')
def test_duplicate_key(act: Action):
    with act.db.connect() as con:
        run(con, 'create table t (id int, code int)')
        run(con, 'insert into t values (1, 10)', 'insert into t values (2, 10)')
        ddl = 'create unique index ux_code on t(code)'
        error = check_error(con, ddl, ISC_NO_DUP, ISC_IDX_KEY_VALUE)
        assert 'UX_CODE' in error and '"CODE" = 10' in error
        run(con, 'update t set code=20 where id=2')
        run(con, ddl)
        assert con.cursor().execute('select id from t where code=20 plan (t index(ux_code))').fetchall() == [(2,)]


@pytest.mark.version('>=5')
def test_foreign_key(act: Action):
    with act.db.connect() as con:
        run(con, 'create table parent (id int not null primary key)',
                 'create table child (id int, parent_id int)')
        run(con, 'insert into parent values (1)', 'insert into child values (1, 1)',
                 'insert into child values (2, 999)', 'insert into child values (3, null)')
        ddl = 'alter table child add constraint fk_child foreign key (parent_id) references parent(id)'
        error = check_error(con, ddl, ISC_FOREIGN_KEY, ISC_FK_TARGET_MISSING, ISC_IDX_KEY_VALUE)
        assert 'FK_CHILD' in error and '"PARENT_ID" = 999' in error
        run(con, 'update child set parent_id=1 where parent_id=999')
        run(con, ddl)
        assert con.cursor().execute("""
            select id from child where parent_id=1 plan (child index(fk_child)) order by id
        """).fetchall() == [(1,), (2,)]


@pytest.mark.version('>=5')
@pytest.mark.parametrize('definition', ['computed by (100 / (a - 20))', '(b) where 100 / (a - 20) > 0'],
                         ids=['expression', 'condition'])
def test_evaluation_error(act: Action, definition):
    with act.db.connect() as con:
        run(con, 'create table t (a int, b int)')
        run(con, 'insert into t values (30, 1)', 'insert into t values (20, 2)')
        ddl = f'create index ix_eval on t {definition}'
        check_error(con, ddl, ISC_INTEGER_DIVIDE_BY_ZERO)
        run(con, 'update t set a=40 where a=20')
        run(con, ddl)
    validate(act)


@pytest.mark.version('>=5')
def test_back_versions(act: Action):
    with act.db.connect() as con, act.db.connect() as writer:
        run(con, 'create table t (id int not null, k int, flag int, payload int)')
        run(con, 'insert into t values (1, 10, 1, 1)', 'insert into t values (2, 20, 1, 1)',
                 'insert into t values (3, 30, 1, 1)', 'insert into t values (4, 40, 0, 1)',
                 'insert into t values (5, 50, 1, 1)')

        # Retain old versions until the indexes have been built. Cover an
        # unchanged key, a change back to the original key, both transitions
        # of the partial index predicate and reuse of a deleted record's key.
        con.begin(tpb(Isolation.SNAPSHOT))
        cur = con.cursor()
        snapshot = 'select count(*), sum(k) from t'
        assert cur.execute(snapshot).fetchone() == (5, 150)
        run(writer, 'update t set payload=2 where id=1', 'update t set k=21 where id=2',
                    'update t set flag=0 where id=3', 'update t set flag=1 where id=4',
                    'delete from t where id=5')
        run(writer, 'update t set payload=3 where id=1', 'update t set k=20 where id=2',
                    'insert into t values (6, 50, 1, 1)', 'insert into t values (7, 21, 1, 1)')
        assert cur.execute(snapshot).fetchone() == (5, 150)
        run(con, 'create unique index ux_k on t(k)',
                 'create unique index ux_partial on t computed by (k + 10) where flag=1')

        all_keys = 'select id,k,payload from t where k between 0 and 100 plan (t index(ux_k)) order by id'
        active = """select id from t where k+10 between 0 and 100 and flag=1
                    plan (t index(ux_partial)) order by id"""
        assert cur.execute(all_keys).fetchall() == [
            (1, 10, 3), (2, 20, 1), (3, 30, 1), (4, 40, 1), (6, 50, 1), (7, 21, 1)]
        assert cur.execute(active).fetchall() == [(1,), (2,), (4,), (6,), (7,)]
        assert cur.execute('select id from t where k=10 plan (t index(ux_k))').fetchall() == [(1,)]
        assert cur.execute('select id from t where k=50 plan (t index(ux_k))').fetchall() == [(6,)]
        assert cur.execute('select id from t where k=21 plan (t index(ux_k))').fetchall() == [(7,)]
        run(con, 'update t set k=90 where id=1', 'delete from t where id=6',
                 'insert into t values (8, 10, 1, 4)')
        assert cur.execute(all_keys).fetchall() == [
            (1, 90, 3), (2, 20, 1), (3, 30, 1), (4, 40, 1), (7, 21, 1), (8, 10, 4)]
        assert cur.execute(active).fetchall() == [(1,), (2,), (4,), (7,), (8,)]
    validate(act)


@pytest.mark.version('>=6')
def test_multiple_pointer_pages(act: Action):
    with act.db.connect() as con:
        run(con, "set time zone '+12:00'", 'set decfloat round half_up')
        run(con, """create table t (id int not null, k int, n varchar(20),
                                    stamp timestamp with time zone, payload varchar(180))""")
        run(con, """
            execute block as
                declare i int = 0;
            begin
                while (i < 80000) do
                begin
                    insert into t values (:i, mod(:i, 40),
                        case mod(:i, 4) when 0 then null when 1 then '' when 2 then 'alpha' else 'beta' end,
                        timestamp '2026-04-04 18:02:00 +00:00',
                        rpad(cast(:i as varchar(10)), 180, 'abcdefghijk0123456789'));
                    i = i + 1;
                end
            end
        """)
        # A tie in the seventeenth significant digit distinguishes HALF_UP
        # from the default HALF_EVEN on a pooled worker attachment.
        rounded = 'cast(cast(10000 + mod(id, 2) as decfloat(34)) + 0.000000000005 as decfloat(16))'
        run(con, 'alter table t add constraint pk_t primary key (id)',
                 'create index ix_n on t(n)',
                 'create descending index ix_desc on t(k,n)',
                 'create index ix_stamp on t computed by (cast(stamp as date))',
                 f'create index ix_round on t computed by ({rounded})')
        run(con, 'create unique index ux_partial on t computed by (id * 2) where k=7 concurrently')
        run(con, 'create index ix_k on t(k) concurrently')
        run(con, 'alter index ix_k inactive')
        run(con, 'alter index ix_k active concurrently')

        # Any worker can find the first duplicate. It must report a key value.
        error = check_error(con, 'create unique index ux_bad on t(k)', ISC_NO_DUP, ISC_IDX_KEY_VALUE)
        assert 'UX_BAD' in error and '"K" = ' in error

        cur = con.cursor()

        def counts(condition, index):
            sql = f'select count(*), sum(id) from t where {condition} plan (t index({index}))'
            return cur.execute(sql).fetchone()

        assert counts('id >= 0', 'pk_t') == (80000, 3199960000)
        assert counts('n is null', 'ix_n')[0] == 20000
        assert counts("n = ''", 'ix_n')[0] == 20000
        assert counts("k=2 and n='alpha'", 'ix_desc')[0] == 2000
        assert counts("cast(stamp as date) = date '2026-04-05'", 'ix_stamp')[0] == 80000
        assert counts(f'{rounded}=10000.00000000001', 'ix_round')[0] == 40000
        assert counts('k=7 and id*2>=0', 'ux_partial') == (2000, 79974000)
        assert counts('k=11', 'ix_k')[0] == 2000
        run(con, 'update t set k=11 where k=7', 'delete from t where k=2')
        assert counts('k=7 and id*2>=0', 'ux_partial')[0] == 0
        assert counts('k=11', 'ix_k')[0] == 4000
        assert counts("k=2 and n='alpha'", 'ix_desc')[0] == 0
    validate(act)


@pytest.mark.version('>=6')
def test_concurrent_writes(act: Action):
    # Hold the first key on an unrelated row lock until the writer commits.
    # A sequence is visible across attachments without committing the DDL.
    with act.db.connect() as gate, act.db.connect() as ddl, act.db.connect() as writer:
        run(gate, 'create table scan_gate (n integer)', 'create sequence scan_started',
                  'create table t (id int not null primary key, k int)')
        run(gate, 'insert into scan_gate values (0)', """
            create function gated_key(x integer) returns integer deterministic
            as
                declare v integer;
            begin
                if (x = 1) then
                begin
                    v = gen_id(scan_started, 1);
                    select n from scan_gate with lock into :v;
                end
                return x;
            end
        """, """
            execute block as
                declare i int = 0;
            begin
                while (i < 80000) do
                begin
                    i = i + 1;
                    insert into t values (:i, :i);
                end
            end
        """)

        def build():
            ddl.begin(tpb(Isolation.READ_COMMITTED, lock_timeout=30))
            run(ddl, 'create index ix_live on t computed by (gated_key(k)) concurrently')

        cur = gate.cursor()
        assert cur.execute('select n from scan_gate with lock').fetchall() == [(0,)]
        with ThreadPoolExecutor(max_workers=1) as pool:
            future = pool.submit(build)
            try:
                deadline = monotonic() + 15
                while cur.execute('select gen_id(scan_started, 0) from rdb$database').fetchone()[0] == 0:
                    if future.done():
                        future.result()
                        pytest.fail('Index build did not evaluate the first key')
                    assert monotonic() < deadline, 'Index scan did not reach the gate'
                    sleep(0.01)

                writer.begin(tpb(Isolation.READ_COMMITTED, lock_timeout=5))
                # Row 2 is on the blocked worker's first page. Other workers
                # may already have processed rows near the end of the table.
                run(writer, 'update t set k=80002 where id=2',
                            'update t set k=80003 where id=77000', 'delete from t where id=78000',
                            'insert into t values (90000, 90001)')
                assert not future.done(), 'The write must commit during the scan'
            finally:
                gate.rollback()
            future.result(timeout=30)

        sql = 'select count(*), sum(k) from t where gated_key(k)>=0 plan (t {})'
        assert cur.execute(sql.format('natural')).fetchone() == (80000, 3200135004)
        assert cur.execute(sql.format('index(ix_live)')).fetchone() == (80000, 3200135004)
        assert cur.execute("""
            select id, k from t where gated_key(k) in (2, 77000, 78000, 80002, 80003, 90001)
            plan (t index(ix_live)) order by id
        """).fetchall() == [(2, 80002), (77000, 80003), (90000, 90001)]
    validate(act)
