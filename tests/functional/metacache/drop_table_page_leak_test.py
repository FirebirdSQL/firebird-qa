#coding:utf-8

"""
ID:          functional.metacache.drop_table_page_leak
ISSUE:       https://github.com/FirebirdSQL/firebird/issues/NNNN
TITLE:       DROP TABLE doesn't free the table's pages: the database file grows with every create/fill/drop cycle
DESCRIPTION:
    A table of 20000 rows is created, filled and dropped, ten times. Before the shared metadata cache the
    pages of each dropped table are reused by the next one, so the database ends at the size it had after the
    first cycle. Test compares MON$DATABASE.MON$PAGES after the first and after the tenth cycle; up to 150
    pages (one such table) are allowed for the growth of the system tables, 5.0.4 grows by 24.
NOTES:
    Confirmed on 6.0.0.2610 (ab8ca77377): 465 pages after one cycle, 1907 after ten, and gfix -v -full
    reports 1394 orphan pages. Same at cbc687dbe7 (merge of branch 'metacache'); at its parent 5a65d481da
    and on 5.0.4 the file doesn't grow and gfix reports none.
"""

import pytest
from firebird.qa import *

db = db_factory()

CYCLE = """
    create table t (id int, pad varchar(200));
    commit;
    set term ^;
    execute block as
        declare i int = 0;
    begin
        while (i < 20000) do
        begin
            insert into t values (:i, lpad('', 200, 'x'));
            i = i + 1;
        end
    end
    ^
    set term ;^
    commit;
    drop table t;
    commit;
"""

test_script = f"""
    set list on;
    create table k (i int);
    commit;
    {CYCLE}
    create global temporary table pages_after_1 (n bigint) on commit preserve rows;
    commit;
    insert into pages_after_1 select mon$pages from mon$database;
    {CYCLE * 9}
    select iif(d.mon$pages - p.n <= 150, 'not grown', 'grew by ' || (d.mon$pages - p.n) || ' pages') as file_size
    from mon$database d cross join pages_after_1 p;
"""

act = isql_act('db', test_script, substitutions = [('[ \t]+', ' ')])

expected_stdout = """
    FILE_SIZE not grown
"""

@pytest.mark.version('>=3.0')
def test_1(act: Action):
    act.expected_stdout = expected_stdout
    act.execute(combine_output = True)
    assert act.clean_stdout == act.clean_expected_stdout
