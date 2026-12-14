"""Fixed values that tests in more than one module share and no helper module owns.

Values only the service tests and their fakes use belong in `fakes`, and values only
the database helpers and their tests use belong in `records`.
"""

from datetime import UTC, datetime
from uuid import UUID

# The time records archived in a test's setup are archived at, apart from the time
# the code under test archives at, so a test can tell a record it archived from
# one the code archived.
ARCHIVED_AT = datetime(2026, 11, 1, tzinfo=UTC)

# An archive time before `ARCHIVED_AT`, for records archived before their item
# category was.
EARLIER = datetime(2026, 10, 1, tzinfo=UTC)

# The build label tests set as `APP_BUILD`.
BUILD_LABEL = "0.2.0-dev.47+1a2b3c4"

# The key the resource tests send to repeat a create request.
IDEMPOTENCY_KEY = "5b0c3f3e-8f0a-4d55-9a6e-2f1d7c3b9e41"

# An origin tests allow for CORS.
ALLOWED_ORIGIN = "http://frontend.test"

# The user that probe routes create, for tests of what a request writes.
WRITTEN_USER_ID = UUID("00000000-0000-7000-8000-0000000000c1")
