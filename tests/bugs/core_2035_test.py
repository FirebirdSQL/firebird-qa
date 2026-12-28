#coding:utf-8

"""
ID:          issue-2472
ISSUE:       https://github.com/FirebirdSQL/firebird/issues/2472
TITLE:       Dependent computed by fields not exported correctly (CORE-2035)
DESCRIPTION:
    The reporter's ORDERS / ORDER_ITEMS: ORDERS gets, after both tables exist, a computed column that reads
    ORDER_ITEMS (whose own computed columns read each other). 'isql -x' put the full COMPUTED BY expression into
    CREATE TABLE ORDERS, ahead of CREATE TABLE ORDER_ITEMS, so the extracted script could not be replayed.
    Test extracts the metadata, replays it into a second, empty database - which must give no errors - then fills
    both tables there and checks that every computed column evaluates.
NOTES:
    [07.12.2026] andrevanzuydam
        Guarded precondition: ORDERS must be extracted before ORDER_ITEMS, otherwise there is no forward reference
        and the test would pass for the wrong reason.
        Fixed in 3.0.0 by 44cf5c717b ("Fixed CORE-5089 - Metadata extration (ISQL -X)"): CREATE TABLE gets
        COMPUTED BY (NULL) and a later "Computed fields" section sets the expressions with ALTER TABLE.
        Confirmed bug on 2.5.9.27139: replaying the extracted script fails on CREATE TABLE ORDERS
        (Table unknown ORDER_ITEMS), so ORDERS is missing in the copy and the check script fails on it.
    [28.12.2026] pzotov
        Checked on 6.0.0.2626-1e3faa8; 5.0.5.2084-e26b265; 4.0.8.3400-572294c; 3.0.15.33940-33ddb0c
"""

import re
import pytest
from firebird.qa import *

init_script = """
    create table orders (
        id bigint not null primary key,
        promo_code_discount numeric(5, 2) default 0 not null
    );
    create table order_items (
        id bigint not null primary key,
        id_order bigint not null,
        number_of_items integer not null,
        price_per_item numeric(12, 2) not null,
        discount numeric(5, 2) default 0 not null,
        price_per_item_with_discount computed by (price_per_item * ((100 - discount) / 100)),
        total_item_price computed by (price_per_item_with_discount * number_of_items)
    );
    alter table orders add total_order_price computed by (
        (select coalesce(sum(total_item_price), 0) from order_items where order_items.id_order = orders.id)
        * ((100 - promo_code_discount) / 100)
    );
    commit;
"""

check_script = """
    set list on;
    insert into orders (id, promo_code_discount) values (1, 10);
    insert into order_items (id, id_order, number_of_items, price_per_item, discount) values (1, 1, 2, 10, 0);
    insert into order_items (id, id_order, number_of_items, price_per_item, discount) values (2, 1, 1, 100, 50);
    select i.id, i.price_per_item_with_discount, i.total_item_price from order_items i order by i.id;
    select o.total_order_price from orders o;
"""

db = db_factory(init = init_script)
db_b = db_factory(filename = 'tmp-issue-2472.fdb')

act = python_act('db', substitutions = [('[ \t]+', ' ')])

expected_stdout = """
    ID 1
    PRICE_PER_ITEM_WITH_DISCOUNT 10.0000
    TOTAL_ITEM_PRICE 20.0000
    ID 2
    PRICE_PER_ITEM_WITH_DISCOUNT 50.0000
    TOTAL_ITEM_PRICE 50.0000
    TOTAL_ORDER_PRICE 63.000000
"""

@pytest.mark.version('>=3.0')
def test_1(act: Action, db_b: Database):
    meta = act.extract_meta()
    act.reset()

    # ORDERS must come first in the script, or nothing is referenced before it exists.
    pos = {}
    for name in ('ORDERS', 'ORDER_ITEMS'):
        m = re.search(r'CREATE TABLE\s+(\S+\.)?"?' + name + r'"?\s*\(', meta, re.IGNORECASE)
        assert m, f'CREATE TABLE {name} not found in the extracted metadata'
        pos[name] = m.start()
    assert pos['ORDERS'] < pos['ORDER_ITEMS'], 'ORDER_ITEMS extracted before ORDERS: no forward reference to test'

    # The extracted script must replay into an empty database without errors.
    act.isql(switches = ['-q'], use_db = db_b, input = meta, combine_output = True)
    assert act.clean_stdout == ''
    act.reset()

    # And the computed columns must work in the copy.
    act.expected_stdout = expected_stdout
    act.isql(switches = ['-q'], use_db = db_b, input = check_script, combine_output = True)
    assert act.clean_stdout == act.clean_expected_stdout
