#coding:utf-8
"""
ID:          issue-1275
ISSUE:       https://github.com/FirebirdSQL/firebird/issues/1275
TITLE:       No exception on revoking role without admin-option (CORE-882)
DESCRIPTION:
    The reporter's setup: ROLE_1 is granted to user U1 WITH ADMIN OPTION, ROLE_2 without it.
    As U1, granting and revoking ROLE_1 to/from U2 works, and granting ROLE_2 fails.
    Then SYSDBA grants ROLE_2 to U2, and U1 tries to revoke it. That revoke used to do nothing,
    silently: now it must fail (U1 is not the grantor and has no admin option) and ROLE_2 must
    stay granted to U2.
NOTES:
    [07.12.2026] andrevanzuydam
        The error says "is not grantor", not "no admin option": the role-to-user revoke check accepts the
        grantor, the role owner, a user with ADMIN OPTION or the GRANT_REVOKE_ON_ANY_OBJECT privilege.
        Fixed by f9b7195280 ("Fixed CORE-1083 - engine silently ignored attempt to revoke privilege", 2.1.0).
        No build older than 2.1 was available to confirm the bug.
        Checked on 6.0.0.2550-427c899009 (this test); 5.0.4.1812 and 3.0.8.33535 (the test's script, embedded
        isql); 2.5.9.27139 (same script by hand: same result, messages without the "-GRANT/REVOKE failed" line).
        SQL schema name (6.0+), single and double quotes are suppressed in the output, see $QA_HOME/README.substitutions.md.
    [28.12.2026] pzotov
        ::: NOTE ::: Usage of substitutions from `$QA_HOME/README.substitutions.md` in order to suppressed schema names
        was deprecated by dimitr. Currently this test left unchanged but later it must be re-implemented.
        Checked on 6.0.0.2626-1e3faa8; 5.0.5.2084-e26b265; 4.0.8.3400-572294c; 3.0.15.33940-33ddb0c
"""

import pytest
from firebird.qa import *

db = db_factory()
tmp_u1 = user_factory('db', name = 'tmp_c0882_u1', password = '123')
tmp_u2 = user_factory('db', name = 'tmp_c0882_u2', password = '456')
tmp_role_1 = role_factory('db', name = 'tmp_c0882_role_1')
tmp_role_2 = role_factory('db', name = 'tmp_c0882_role_2')

substitutions = [('[ \t]+', ' ')]
addi_subst_settings = QA_GLOBALS['schema_n_quotes_suppress']
addi_subst_tokens = addi_subst_settings['addi_subst']
for p in addi_subst_tokens.split(' '):
    substitutions.append( (p, '') )

act = isql_act('db', substitutions = substitutions)

@pytest.mark.version('>=3.0')
def test_1(act: Action, tmp_u1: User, tmp_u2: User, tmp_role_1: Role, tmp_role_2: Role):
    u1 = tmp_u1.name.upper()
    u2 = tmp_u2.name.upper()
    r1 = tmp_role_1.name.upper()
    r2 = tmp_role_2.name.upper()

    test_sql = f"""
        set list on;
        grant {r1} to user {u1} with admin option;
        grant {r2} to user {u1};
        commit;

        connect '{act.db.dsn}' user '{u1}' password '{tmp_u1.password}';
        set echo on;
        grant {r1} to user {u2};
        revoke {r1} from user {u2};
        grant {r2} to user {u2};
        commit;
        set echo off;

        connect '{act.db.dsn}' user '{act.db.user}' password '{act.db.password}';
        grant {r2} to user {u2};
        commit;

        connect '{act.db.dsn}' user '{u1}' password '{tmp_u1.password}';
        set echo on;
        revoke {r2} from user {u2};
        commit;
        set echo off;

        connect '{act.db.dsn}' user '{act.db.user}' password '{act.db.password}';
        select trim(p.rdb$relation_name) as granted_role, p.rdb$privilege as priv, trim(p.rdb$grantor) as grantor
        from rdb$user_privileges p
        where p.rdb$user = '{u2}'
        order by 1;
    """

    expected_stdout = f"""
        grant {r1} to user {u2};
        revoke {r1} from user {u2};
        grant {r2} to user {u2};
        Statement failed, SQLSTATE = 28000
        unsuccessful metadata update
        -GRANT failed
        -user {u1} has no grant admin option on SQL role {r2}
        commit;
        set echo off;
        revoke {r2} from user {u2};
        Statement failed, SQLSTATE = 42000
        unsuccessful metadata update
        -REVOKE failed
        -{u1} is not grantor of ROLE on {r2} to {u2}.
        commit;
        set echo off;
        GRANTED_ROLE {r2}
        PRIV M
        GRANTOR {act.db.user.upper()}
    """

    act.expected_stdout = expected_stdout
    act.isql(switches = ['-q'], input = test_sql, combine_output = True)
    assert act.clean_stdout == act.clean_expected_stdout
