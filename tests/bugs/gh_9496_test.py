#coding:utf-8

"""
ID:          issue-9496
ISSUE:       https://github.com/FirebirdSQL/firebird/issues/9496
TITLE:       DROP TABLE doesn't free the table's pages: the database file grows with every create/fill/drop cycle
DESCRIPTION:
    A table of 20000 rows is created, filled and dropped, ten times in one attachment. Two more attachments
    follow that only read: the pages of a dropped table are freed once a later attachment opens the database
    and every transaction that saw the drop has ended. Then another ten cycles, in a new attachment, must
    reuse those pages. Test compares MON$DATABASE.MON$PAGES after the first ten cycles and after the second
    ten; up to 150 pages (one such table) are allowed for the growth of the system tables.
NOTES:
    At the default page size of 8192, one table of 20000 such rows takes 158 pages on 6.0.0.2626
    (214 on 5.0.4): the 150 page limit of gh_9496_test.py is just under one table, the 50 page
    limit of gh_9496_move_test.py about a third of one. With another page size or row count,
    measure one table the same way (MON$PAGES before and after) and scale both limits from it.
    Confirmed on 6.0.0.2610 (ab8ca77377) and at 370a178c83: the second ten cycles grow the database from
    1843 to 3443 pages, the RDB$PAGES rows of the dropped tables are erased but their pages are never freed,
    and gfix -v -full reports them as orphans. Same at cbc687dbe7 (merge of branch 'metacache'); at its
    parent 5a65d481da and on 5.0.4 the file doesn't grow and gfix reports none.
"""

import re
import pytest
from firebird.qa import *

db = db_factory()

act = python_act('db')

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

@pytest.mark.version('>=3.0')
def test_1(act: Action):
    first = pages_after(act, CYCLE * 10)
    pages_after(act, '')
    pages_after(act, '')
    second = pages_after(act, CYCLE * 10)

    growth = second - first
    act.reset()
    act.expected_stdout = 'not grown'
    act.stdout = 'not grown' if growth <= 150 else f'grew by {growth} pages'
    assert act.clean_stdout == act.clean_expected_stdout
