import os
import sys

import pytest

from src.database.database import Database


ROOT_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
if ROOT_DIR not in sys.path:
    sys.path.insert(0, ROOT_DIR)


@pytest.fixture
def db():
    database = Database(':memory:')
    yield database
    database.close()
