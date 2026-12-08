from __future__ import annotations

from app.auth.security import generate_session_token, hash_password, verify_password


def test_password_hash_matches() -> None:
    password = "SenhaForte123"
    password_hash = hash_password(password)
    assert password_hash != password
    assert verify_password(password, password_hash)
    assert not verify_password("outra_senha", password_hash)


def test_session_token_has_minimum_entropy() -> None:
    first = generate_session_token()
    second = generate_session_token()
    assert first != second
    assert len(first) >= 40
