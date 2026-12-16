"""Plain helpers and constants that test files share (TICKET-945).

A test file never imports from another test file: what two of them share lives here.
Fixtures stay in a conftest.py or in the test file that uses them.

A new page test gets its record here, not by building one (TICKET-1126): tests/helpers/worlds.py
holds the records -- a trader signed up and consented, a file uploaded, the Mirror's 40 trips --
built once per worker, and worlds.client_from(<record>, engine) gives a test a signed-in client
on its own copy. A record the test needs that is not there yet is added to worlds.RECORDS.
tests/unit/repo/test_tests_use_shared_records.py refuses a new test file that calls
create_app( or TestClient(, signs up or consents by HTTP, or posts to /upload/demo.
"""
