#coding:utf-8

"""
ID:          issue-6498
ISSUE:       https://github.com/FirebirdSQL/firebird/issues/6498
TITLE:       Error "Nested aggregate functions are not allowed" [CORE6256]
DESCRIPTION:
NOTES:
    [29.12.2026] pzotov
    Query from this test started compile w/o errors since:
        6x: 05.11.2026  61cce64a4a "Attempt to fix #8012: SELECT crashes the server" / 93846a2926 "Merge commit from fork" + 77d81859c2 "Postfix for #8012" (BoolNodes.h: predicates EXISTS / IN / ALL / SINGULAR)
        5x: 361e0024d9 + postfix 208ec7957b // 05.11.2026
        4x: 09fad7a3d2 "Backported fix for #8012" // 07.12.2026
        3x: 8a93794956 "Backported fix for #8012" // 07.12.2026
    Checked on 6.0.0.2627-c22c04e; 5.0.5.2087-a43c5c4; 4.0.9.3400-1a43289; 3.0.15.33940-33ddb0c.
"""

import pytest
from firebird.qa import *

db = db_factory()

test_script = """
    set bail on;
    set list on;
    set term ^;
    create or alter procedure ktfj_valtoszam(
        a_ktfj_id int
       ,a_rt_mert_id int
       ,a_kf_mert_id int
    ) returns (
        szorzo int
    )
    as begin
        szorzo = a_ktfj_id + a_rt_mert_id + a_kf_mert_id;
        suspend;
    end
    ^
    recreate table ktrt(
        vdb int
       ,db int
       ,ktdb int
       ,mert_id int
    )
    ^

    recreate table ktkf(
        keszlet_db int
       ,ktfj_id int
       ,mert_id int
    )
    ^
    set term ;^
    commit;

    select
    sum (
        kf.keszlet_db +
        (
            select
            sum (
            (
                case when rt.vdb is null then rt.db else rt.vdb end - coalesce(rt.ktdb, 0)
            )
            *
            (
                select kv.szorzo
                from ktfj_valtoszam(kf.ktfj_id, rt.mert_id, kf.mert_id) kv)
            )
            from ktrt rt
        )
    ) szabad_db
    from ktkf kf;
"""

substitutions = [('[ \t]+', ' ')]
act = isql_act('db', test_script, substitutions = substitutions)

expected_stdout = """
    SZABAD_DB <null>  
"""

@pytest.mark.version('>=3.0.15')
def test_1(act: Action):
    act.expected_stdout = expected_stdout
    act.execute(combine_output = True)
    assert act.clean_stdout == act.clean_expected_stdout
