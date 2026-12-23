"""Fixed values that tests in more than one module share and no helper module owns.

Values the fakes use belong in `fakes`, values only the service tests use belong in
`service_helpers`, and values only the database helpers and their tests use belong in
`records`.
"""

from datetime import UTC, datetime
from decimal import Decimal
from uuid import UUID

from app.domain.items import Size, SizeUnit

# The time records archived in a test's setup are archived at, apart from the time
# the code under test archives at, so a test can tell a record it archived from
# one the code archived.
ARCHIVED_AT = datetime(2026, 11, 1, tzinfo=UTC)

# An archive time before `ARCHIVED_AT`, for records archived before their item
# category was.
EARLIER = datetime(2026, 10, 1, tzinfo=UTC)

# Sizes the item service and repository tests give items.
TWO_LITRES = Size(Decimal(2), SizeUnit.L)
HALF_LITRE = Size(Decimal(500), SizeUnit.ML)

# The build label tests set as `APP_BUILD`.
BUILD_LABEL = "0.2.0-dev.47+1a2b3c4"

# The Idempotency-Key tests send to repeat a create request.
IDEMPOTENCY_KEY = "5b0c3f3e-8f0a-4d55-9a6e-2f1d7c3b9e41"

# An origin tests allow for CORS.
ALLOWED_ORIGIN = "http://frontend.test"

# The user that probe routes create, for tests of what a request writes.
WRITTEN_USER_ID = UUID("00000000-0000-7000-8000-0000000000c1")

# The default categories, by name and type, and links a provisioned user gets.
EXPECTED_DEFAULT_TRANSACTION_CATEGORIES = {
    ("Salary", "income"),
    ("Groceries", "expense"),
    ("Rent", "expense"),
    ("Bills", "expense"),
}
EXPECTED_DEFAULT_ITEM_CATEGORIES = {
    "Food & Drink",
    "Household",
    "Personal Care",
    "General / Other",
}
EXPECTED_DEFAULT_CATEGORY_LINKS = {
    ("Salary", "General / Other"),
    ("Groceries", "Food & Drink"),
    ("Groceries", "Household"),
    ("Groceries", "Personal Care"),
    ("Rent", "General / Other"),
    ("Bills", "Household"),
    ("Bills", "General / Other"),
}
