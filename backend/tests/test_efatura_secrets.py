"""GIL-138. Sandbox credentials are per taxpayer and are not a password column."""

from datetime import date

import pytest

from app.core.config import get_settings
from app.core.startup import validate_configuration
from app.models.efatura import EfaturaSubject
from app.services.efatura import (
    EFaturaConfigError,
    EFaturaDisabled,
    FixtureEFaturaClient,
    InvoiceQuery,
    SoapEFaturaClient,
    build_efatura_client,
    sandbox_credentials,
)


@pytest.fixture(autouse=True)
def _fresh_settings():
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


def test_subjects_have_no_password_column():
    names = {column.name for column in EfaturaSubject.__table__.columns}
    assert "password" not in names
    assert names == {"user_id", "taxpayer_nif", "updated_at"}


def test_empty_defaults_have_no_secrets_and_the_fixture_needs_none(monkeypatch):
    monkeypatch.delenv("EFATURA_SANDBOX_SECRETS", raising=False)
    monkeypatch.delenv("EFATURA_USERNAME", raising=False)
    monkeypatch.delenv("EFATURA_PASSWORD", raising=False)
    get_settings.cache_clear()
    settings = get_settings()
    assert sandbox_credentials(settings) == {}
    assert not any("EFATURA" in warning for warning in validate_configuration())

    monkeypatch.setattr(settings, "efatura_pull_enabled", True)
    monkeypatch.setattr(settings, "efatura_endpoint", "")
    client = build_efatura_client(settings)
    assert isinstance(client, FixtureEFaturaClient)
    assert client.fetch(InvoiceQuery("555555555", date(2026, 1, 1), date(2026, 1, 31)))


def test_pull_stays_off_without_the_flag():
    with pytest.raises(EFaturaDisabled):
        build_efatura_client(get_settings())


def test_each_taxpayer_uses_only_its_own_secret():
    client = SoapEFaturaClient(
        endpoint="https://example.test/ws",
        at_public_key_pem="test-public-key",
        secrets={
            "111111111": ("111111111/1", "secret-a"),
            "222222222": ("222222222/9", "secret-b"),
        },
    )
    assert client.username_for("111111111") == "111111111/1"
    assert client.username_for("222222222") == "222222222/9"
    assert client._secrets["111111111"][1] == "secret-a"
    assert client._secrets["222222222"][1] == "secret-b"
    with pytest.raises(EFaturaConfigError):
        client.username_for("333333333")
    with pytest.raises(NotImplementedError):
        client.fetch(InvoiceQuery("222222222", date(2026, 1, 1), date(2026, 1, 31)))
    with pytest.raises(EFaturaConfigError):
        client.fetch(InvoiceQuery("333333333", date(2026, 1, 1), date(2026, 1, 31)))


def test_a_secret_cannot_be_stored_under_another_taxpayers_key():
    with pytest.raises(EFaturaConfigError):
        SoapEFaturaClient(
            endpoint="https://example.test/ws",
            at_public_key_pem="test-public-key",
            secrets={"111111111": ("222222222/1", "secret-a")},
        )


def test_legacy_password_applies_only_to_its_own_nif(monkeypatch):
    monkeypatch.setenv("EFATURA_PULL_ENABLED", "true")
    monkeypatch.setenv("EFATURA_ENDPOINT", "https://example.test/ws")
    monkeypatch.setenv("EFATURA_USERNAME", "111111111/1")
    monkeypatch.setenv("EFATURA_PASSWORD", "secret-a")
    monkeypatch.setenv(
        "EFATURA_SANDBOX_SECRETS",
        '{"222222222":{"username":"222222222/9","password":"secret-b"}}',
    )
    monkeypatch.setenv("EFATURA_AT_PUBLIC_KEY_PEM", "test-public-key")
    get_settings.cache_clear()

    client = build_efatura_client(get_settings())
    assert client.username_for("111111111") == "111111111/1"
    assert client.username_for("222222222") == "222222222/9"
    assert client._secrets["222222222"][1] != "secret-a"
    with pytest.raises(EFaturaConfigError):
        client.username_for("333333333")


def test_fetch_does_not_open_a_socket(monkeypatch):
    def boom(*args, **kwargs):
        raise AssertionError("socket opened")

    monkeypatch.setattr("socket.socket", boom)
    monkeypatch.setattr("socket.create_connection", boom)
    client = SoapEFaturaClient(
        endpoint="https://example.test/ws",
        at_public_key_pem="test-public-key",
        secrets={"111111111": ("111111111/1", "secret-a")},
    )
    with pytest.raises(NotImplementedError):
        client.fetch(InvoiceQuery("111111111", date(2026, 1, 1), date(2026, 1, 31)))


def test_invalid_secret_json_warns_and_does_not_refuse_to_boot(monkeypatch):
    settings = get_settings()
    monkeypatch.setattr(settings, "efatura_pull_enabled", True)
    monkeypatch.setattr(settings, "efatura_endpoint", "https://example.test/ws")
    monkeypatch.setattr(settings, "efatura_sandbox_secrets", "{")
    monkeypatch.setattr(settings, "efatura_at_public_key_pem", "test-public-key")
    warnings = validate_configuration()
    assert any("EFATURA_SANDBOX_SECRETS" in warning for warning in warnings)
    with pytest.raises(EFaturaConfigError):
        build_efatura_client(settings)
