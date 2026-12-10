import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from royalrips import http


@pytest.fixture(autouse=True)
def reset_http_client():
    """Keep the shared request gate and session from leaking between tests."""
    http.reset()
    yield
    http.reset()
