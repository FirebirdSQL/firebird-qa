# coding:utf-8

"""
ID:          utilities.gbak.tablespace.test_ts_orig
TITLE:       Test restore of a database by gbak with tablespaces with gbak -ts_orig option
DESCRIPTION:
    Init db:
        Create a test tablespaces.
        Create a test tables and indices in the TS.
    Backup db.
    Delete original tablespace files.
    Restore db with -ts_orig option.
    Expect no errors when restoring db.
NOTES:
    [2026.11.19] Zuev, [2026.11.30] pzotov
    Old folder and name of this test: 'functional/restore/test_gbak_ts_orig.py'
    This test is partially covered by 'utilities/gbak/tablespace/test_gbak_ts_preserve_orig_name.py'.
    Checked on 6.0.0.2524-d7d8bf9.
"""

import pytest
from firebird.qa import *
from pathlib import Path

substitutions = [('/.*gbak_ts', 'gbak_ts'), ('.*\\.*gbak_ts', 'gbak_ts')]

db = db_factory()
act = python_act('db', substitutions=substitutions)

restored_db = db_factory(filename='restore.fdb', do_not_create=True)

expected_stdout = """ 
ID                              1
NAME                            One
ID                              2
NAME                            One
ID                              3
NAME                            One

ID                              10
NMB                             1111
DESCRIPTION                     Ten and one digits
ID                              20
NMB                             2222
DESCRIPTION                     Twenty and two digits
ID                              30
NMB                             3333
DESCRIPTION                     Thirty and three digits

ID                              11
PRICE                           1111.11
LINK                            one.com
ID                              22
PRICE                           2222.22
LINK                            two.com
ID                              33
PRICE                           3333.33
LINK                            three.com

RDB$TABLESPACE_NAME             TS1
RDB$TABLESPACE_NAME             TS2
RDB$TABLESPACE_NAME             PRIMARY

RDB$TABLESPACE_NAME             TS3
RDB$TABLESPACE_NAME             TS2
RDB$TABLESPACE_NAME             TS4

RDB$FILE_NAME                   gbak_ts1.dat
RDB$FILE_NAME                   gbak_ts2.dat
RDB$FILE_NAME                   gbak_ts3.dat
RDB$FILE_NAME                   gbak_ts4.dat
"""


@pytest.mark.version('>=6.0')
def test_1(act: Action, restored_db: Database, tmp_path: Path):

    ts_files = {}
    for i in range(1, 5):
        key = f'TS{i}'
        ts_files[key] = Path(tmp_path / f'gbak_ts{i}.dat')

    script = f"""
    create tablespace TS1 FILE '{ts_files['TS1']}';
    create tablespace TS2 FILE '{ts_files['TS2']}';
    create tablespace TS3 FILE '{ts_files['TS3']}';
    create tablespace TS4 FILE '{ts_files['TS4']}';
    commit;

    create table TEST_TABLE1(ID INT UNIQUE, NAME VARCHAR(20) NOT NULL) IN TABLESPACE TS1;
    create table TEST_TABLE2(ID INT UNIQUE, NMB BIGINT, DESCRIPTION VARCHAR(100)) IN TABLESPACE TS2;
    create table TEST_TABLE3(ID INT UNIQUE, PRICE NUMERIC(10,2), LINK VARCHAR(100));
    commit;

    create index IND_TS1 ON TEST_TABLE1(ID) IN TABLESPACE TS3;
    create index IND_TS2 ON TEST_TABLE2(ID, NMB);
    create index IND_TS3 ON TEST_TABLE3(PRICE, LINK) IN TABLESPACE TS4;
    commit;

    insert into TEST_TABLE1 values(1, 'One');
    insert into TEST_TABLE1 values(2, 'One');
    insert into TEST_TABLE1 values(3, 'One');

    insert into TEST_TABLE2 values(10, '1111', 'Ten and one digits');
    insert into TEST_TABLE2 values(20, '2222', 'Twenty and two digits');
    insert into TEST_TABLE2 values(30, '3333', 'Thirty and three digits');

    insert into TEST_TABLE3 values(11, '1111.11', 'one.com');
    insert into TEST_TABLE3 values(22, '2222.22', 'two.com');
    insert into TEST_TABLE3 values(33, '3333.33', 'three.com');
    commit;

    set list on;
    select RDB$TABLESPACE_NAME from RDB$RELATIONS where RDB$RELATION_NAME='TEST_TABLE1';
    select RDB$TABLESPACE_NAME from RDB$RELATIONS where RDB$RELATION_NAME='TEST_TABLE2';
    select RDB$TABLESPACE_NAME from RDB$RELATIONS where RDB$RELATION_NAME='TEST_TABLE3';

    select RDB$TABLESPACE_NAME from RDB$INDICES where RDB$INDEX_NAME='IND_TS1';
    select RDB$TABLESPACE_NAME from RDB$INDICES where RDB$INDEX_NAME='IND_TS2';
    select RDB$TABLESPACE_NAME from RDB$INDICES where RDB$INDEX_NAME='IND_TS3';

    select RDB$FILE_NAME from RDB$TABLESPACES where RDB$TABLESPACE_NAME='TS1';
    select RDB$FILE_NAME from RDB$TABLESPACES where RDB$TABLESPACE_NAME='TS2';
    select RDB$FILE_NAME from RDB$TABLESPACES where RDB$TABLESPACE_NAME='TS3';
    select RDB$FILE_NAME from RDB$TABLESPACES where RDB$TABLESPACE_NAME='TS4';
    """
    act.isql(switches=['-q'], input=script)

    test_db_backup = tmp_path / 'gbak_ts_backup.fbk'
    act.gbak(switches=['-BACKUP_DATABASE', act.db.dsn, test_db_backup])

    for value in ts_files.values():
        if value.is_file():
            value.unlink()

    act.gbak(switches=['-R', test_db_backup, restored_db.dsn, '-ts_orig'])

    check_script = """
    set list on;
    select * from TEST_TABLE1;
    select * from TEST_TABLE2;
    select * from TEST_TABLE3;
    
    select RDB$TABLESPACE_NAME from RDB$RELATIONS where RDB$RELATION_NAME='TEST_TABLE1';
    select RDB$TABLESPACE_NAME from RDB$RELATIONS where RDB$RELATION_NAME='TEST_TABLE2';
    select RDB$TABLESPACE_NAME from RDB$RELATIONS where RDB$RELATION_NAME='TEST_TABLE3';

    select RDB$TABLESPACE_NAME from RDB$INDICES where RDB$INDEX_NAME='IND_TS1';
    select RDB$TABLESPACE_NAME from RDB$INDICES where RDB$INDEX_NAME='IND_TS2';
    select RDB$TABLESPACE_NAME from RDB$INDICES where RDB$INDEX_NAME='IND_TS3';

    select RDB$FILE_NAME from RDB$TABLESPACES where RDB$TABLESPACE_NAME='TS1';
    select RDB$FILE_NAME from RDB$TABLESPACES where RDB$TABLESPACE_NAME='TS2';
    select RDB$FILE_NAME from RDB$TABLESPACES where RDB$TABLESPACE_NAME='TS3';
    select RDB$FILE_NAME from RDB$TABLESPACES where RDB$TABLESPACE_NAME='TS4';
    """
    act.reset()
    act.expected_stdout = expected_stdout
    act.isql(switches=['-q'], input=check_script, use_db=restored_db)
    assert act.clean_stdout == act.clean_expected_stdout
