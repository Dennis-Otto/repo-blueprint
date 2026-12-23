"""Tests of the template: every kind of project renders completely and consistently."""

import pytest

# Its assertions say what they compared, as those of the tests do.
pytest.register_assert_rewrite("test_template.rendering")
