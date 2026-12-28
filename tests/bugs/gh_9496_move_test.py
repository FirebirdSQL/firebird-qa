#coding:utf-8

"""
ID:          issue-9496-move
ISSUE:       https://github.com/FirebirdSQL/firebird/issues/9496
TITLE:       ALTER TABLE SET TABLESPACE never frees the table's old copy
DESCRIPTION:
    A table of 20000 rows is moved from the main file into a tablespace. Two more attachments follow
    that only read: the old copy's pages are freed once a later attachment opens the database and
    every transaction that saw the move has ended. Then a new table of the same size is filled in the
    main file and must reuse those pages. Test compares MON$DATABASE.MON$PAGES (the main file) before
    the new table and after it; up to 50 pages are allowed for the growth of the system tables.
NOTES:
    At the default page size of 8192, one table of 20000 such rows takes 158 pages on 6.0.0.2626
    (214 on 5.0.4): the 150 page limit of gh_9496_test.py is just under one table, the 50 page
    limit of gh_9496_move_test.py about a third of one. With another page size or row count,
    measure one table the same way (MON$PAGES before and after) and scale both limits from it.
    On 6.0 master 370a178c83 the new table grows the main file by about 160 pages (the old copy is
    never freed, gfix -v -full reports its pages as orphans): the move's commit marker in RDB$PAGES
    is taken as rolled back because the table still exists, and erased.
"""

import re
from pathlib import Path
import pytest
from firebird.qa import *

db = db_factory()

act = python_act('db')

FILL = """
    create table {name} (id int, pad varchar(200));
    commit;
    set term ^;
    execute block as
        declare i int = 0;
    begin
        while (i < 20000) do
        begin
            insert into {name} values (:i, lpad('', 200, 'x'));
            i = i + 1;
        end
    end
    ^
    set term ;^
    commit;
"""

PAGES = """
    set list on;
    select mon$pages as pages from mon$database;
"""

def pages_after(act: Action, script: str) -> int:
    act.reset()
    act.isql(switches = ['-q'], input = script + PAGES, combine_output = True)
    found = re.search(r'PAGES\s+(\d+)', act.stdout)
    assert found, act.stdout
    return int(found.group(1))

@pytest.mark.version('>=6.0')
def test_1(act: Action, tmp_path: Path):
    ts_file = tmp_path / 'gh_9496_move.dat'
    ts_file.unlink(missing_ok = True)

    pages_after(act, f"create tablespace ts file '{ts_file}'; commit;" + FILL.format(name = 't'))
    pages_after(act, 'alter table t set tablespace ts; commit;')
    pages_after(act, '')
    first = pages_after(act, '')
    second = pages_after(act, FILL.format(name = 'u'))

    growth = second - first
    act.reset()
    act.expected_stdout = 'not grown'
    act.stdout = 'not grown' if growth <= 50 else f'grew by {growth} pages'
    assert act.clean_stdout == act.clean_expected_stdout
