#coding:utf-8

"""
ID:          issue-791
ISSUE:       791
TITLE:       GPRE bug with dialect 3 database
DESCRIPTION:
    In dialect 3 gpre looked up every quoted token as a possible keyword, so a quoted word
    that spells a keyword was read as that keyword:
    * a C string such as "DATABASE" or "STORE" started a gpre statement (an error), and one
      such as "READY" was replaced, so the generated C didn't compile;
    * a quoted column "COUNT" or "SELECT", or a quoted alias such as "ORDER" or "MAX", was
      read as the keyword;
    * a string literal such as 'COUNT' or 'DATE' was refused, and 'NULL' or 'USER' in an
      INSERT was compiled to a null or to CURRENT_USER instead of the text.
    Test preprocesses one embedded-SQL C file with gpre, against the test
    database, and checks that gpre reports no error, that the C strings reach the
    generated code untouched, and that the two literals are compiled as text.
    It runs gpre twice: with -sql_dialect 3, and with no switch, where gpre takes dialect 3
    from the database as in the report.
    Nothing is compiled or run: the test needs gpre, not a C compiler.
    Two statements that already work are kept as controls: a column and a table that share
    the quoted name "ORDER", the table qualified after the column has been read.
JIRA:        CORE-445
NOTES:
    gpre is taken from the server's bin directory, like isql and gbak; the test is skipped
    where the install has no gpre. gpre attaches to the test database at preprocessing time,
    through the server, as SYSDBA.
"""

import re
import subprocess
from pathlib import Path

import pytest
from firebird.qa import *

init_script = """
    create table t (id integer, s varchar(20), "COUNT" integer, "SELECT" integer, "ORDER" integer);
    create table "ORDER" (id integer);
    create table w (id integer, s varchar(20));
    commit;
"""

db = db_factory(init=init_script)
act = python_act('db', substitutions=[('[ \t]+', ' ')])

tmp_epp = temp_file('tmp_core_0445.epp')
tmp_c = temp_file('tmp_core_0445.c')

C_STRINGS = ['DATABASE', 'STORE', 'MODIFY', 'BASED_ON', 'READY', 'COMMIT', 'FINISH']

EPP_TEXT = """
#include <stdio.h>
EXEC SQL INCLUDE SQLCA;
EXEC SQL SET DATABASE DB = COMPILETIME '{dsn}';

int main(void)
{{
    long v = -1;
    const char* s = "";
    EXEC SQL CONNECT DB;
{c_strings}
    EXEC SQL SELECT "COUNT" INTO :v FROM T WHERE ID = 1;
    EXEC SQL SELECT "SELECT" INTO :v FROM T WHERE ID = 1;
    EXEC SQL SELECT "ORDER".ID INTO :v FROM T "ORDER" WHERE "ORDER".ID = 1;
    EXEC SQL SELECT "MAX".ID INTO :v FROM T "MAX" JOIN T "MIN" ON "MIN".ID = "MAX".ID;
    EXEC SQL UPDATE T SET "SELECT" = 2 WHERE ID = 1;
    EXEC SQL SELECT ID INTO :v FROM T WHERE S = 'COUNT';
    EXEC SQL SELECT ID INTO :v FROM T WHERE S = 'DATE';
    EXEC SQL INSERT INTO W (ID, S) VALUES (1, 'NULL');
    EXEC SQL INSERT INTO W (ID, S) VALUES (2, 'USER');
    EXEC SQL SELECT "ORDER" INTO :v FROM T WHERE ID = 1;
    EXEC SQL SELECT ID INTO :v FROM "ORDER" WHERE "ORDER".ID = 1;
    EXEC SQL DISCONNECT ALL;
    return 0;
}}
"""

def blr_text(word: str) -> str:
    "How gpre writes a text literal into the generated BLR: blr_literal, blr_text, 4,0, 'N','U','L','L'"
    return f"blr_literal, blr_text, {len(word)},0, " + ','.join(f"'{c}'" for c in word)

def find_gpre(act: Action) -> Path:
    gpre = act.bin_dir / 'gpre'
    return gpre if gpre.is_file() else gpre.with_suffix('.exe')

@pytest.mark.version('>=6.0')
def test_1(act: Action, tmp_epp: Path, tmp_c: Path, capsys):
    gpre = find_gpre(act)
    if not gpre.is_file():
        pytest.skip(f'No gpre in {act.bin_dir}')

    db_path = str(act.db.db_path)
    dsn = f'{act.host}/{act.port}:{db_path}' if act.port else f'{act.host}:{db_path}' if act.host else db_path
    c_strings = '\n'.join(f'    s = "{w}";' for w in C_STRINGS)
    tmp_epp.write_text(EPP_TEXT.format(dsn=dsn, c_strings=c_strings))

    # Once with -sql_dialect 3, once with no switch, where gpre takes dialect 3 from the
    # database - the way the issue was reported.
    expected = ''
    for mode, switch in (('-sql_dialect 3', ['-sql_dialect', '3']), ('dialect of the database', [])):
        print(f'gpre with {mode}')
        if tmp_c.exists():
            tmp_c.unlink()
        # A confused gpre can repeat one error forever, so don't wait on it for long.
        try:
            result = subprocess.run([str(gpre), '-c', '-n'] + switch +
                                    ['-user', act.db.user, '-password', act.db.password,
                                     str(tmp_epp), str(tmp_c)],
                                    stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, timeout=60)
            gpre_output, gpre_exit = result.stdout, result.returncode
        except subprocess.TimeoutExpired as e:
            gpre_output = e.output.decode(errors='replace') if isinstance(e.output, bytes) else (e.output or '')
            gpre_exit = 'none, gpre timed out after 60 s'
        for line in gpre_output.splitlines():
            if '(E)' in line:
                # "(E) <file>:<line>: <message>" - keep the message only
                print('gpre error:', re.sub(r'.*\(E\)\s*\S+:\d+:\s*', '', line))
        print('gpre exit code:', gpre_exit)

        generated = tmp_c.read_text() if tmp_c.exists() else ''
        for w in C_STRINGS:
            print(f'C string "{w}":', 'kept' if f's = "{w}";' in generated else 'missing')
        for w in ['NULL', 'USER']:
            print(f"literal '{w}':", 'text' if blr_text(w) in generated else 'not text')

        expected += f"""
            gpre with {mode}
            gpre exit code: 0
        """ + ''.join(f"""
            C string "{w}": kept
        """ for w in C_STRINGS) + """
            literal 'NULL': text
            literal 'USER': text
        """

    act.expected_stdout = expected
    act.stdout = capsys.readouterr().out
    assert act.clean_stdout == act.clean_expected_stdout
