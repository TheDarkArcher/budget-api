"""Writes that several test modules run, some expecting the database to refuse them.

Each is SQL with ``:name`` parameters, for ``bound_tstring``: ``:user`` for the user
a new record belongs to, ``:item_category`` for a new item's category and ``:id``
for the record a statement changes. The names the inserts use are the names of the
records ``make_world`` inserts, in another case.
"""

import pytest

DUPLICATE_PAYEE = "INSERT INTO payees (user_id, name) VALUES (:user, 'SUPERMARKET')"
DUPLICATE_NAMES = [
    pytest.param(
        "INSERT INTO transaction_categories (user_id, name, type)"
        " VALUES (:user, 'GROCERIES', 'expense')",
        id="transaction category",
    ),
    pytest.param(
        "INSERT INTO item_categories (user_id, name) VALUES (:user, 'FOOD & DRINK')",
        id="item category",
    ),
    pytest.param(DUPLICATE_PAYEE, id="payee"),
    pytest.param(
        "INSERT INTO tags (user_id, name) VALUES (:user, 'DAIRY')",
        id="tag",
    ),
    pytest.param(
        "INSERT INTO items (user_id, name, item_category_id)"
        " VALUES (:user, 'MILK', :item_category)",
        id="item",
    ),
]
DELETE_TRANSACTION_CATEGORY = "DELETE FROM transaction_categories WHERE id = :id"
DELETE_PAYEE = "DELETE FROM payees WHERE id = :id"
DELETE_ITEM = "DELETE FROM items WHERE id = :id"
DELETE_ITEM_CATEGORY = "DELETE FROM item_categories WHERE id = :id"
DELETE_USER = "DELETE FROM users WHERE id = :id"
CHANGE_CATEGORY_TYPE = (
    "UPDATE transaction_categories SET type = 'income' WHERE id = :id"
)
RENAME_PAYEE = "UPDATE payees SET name = 'Corner Store' WHERE id = :id"
CHANGE_SIZE_VALUE = "UPDATE item_sizes SET size_value = 3 WHERE id = :id"
