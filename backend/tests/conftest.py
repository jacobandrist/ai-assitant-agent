import pytest
from fastapi.testclient import TestClient
from app.config import Settings
from app.main import create_app


@pytest.fixture
def app(tmp_path):
    return create_app(Settings(data_dir=tmp_path, frontend_dir=tmp_path/'dist', openai_api_key='', app_token='', _env_file=None))


@pytest.fixture
def client(app):
    with TestClient(app) as client:
        yield client


@pytest.fixture(autouse=True)
def no_external_articles(monkeypatch):
    monkeypatch.setattr('app.article_fetch.extract', lambda url: None)
