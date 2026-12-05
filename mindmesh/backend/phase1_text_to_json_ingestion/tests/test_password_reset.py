import pytest
from app.services.password_reset_service import (
    hash_otp,
    hash_reset_token,
    validate_password_strength,
)


def test_hash_otp_consistency():
    h1 = hash_otp("user@example.com", "123456")
    h2 = hash_otp("user@example.com", "123456")
    h_diff_case = hash_otp("USER@EXAMPLE.COM", "123456")
    h_diff_code = hash_otp("user@example.com", "654321")

    assert h1 == h2
    assert h1 == h_diff_case  # Case-insensitive email normalization
    assert h1 != h_diff_code


def test_hash_reset_token():
    t1 = hash_reset_token("some_token_123")
    t2 = hash_reset_token("some_token_123")
    assert t1 == t2
    assert len(t1) == 64  # SHA-256 hex


def test_validate_password_strength():
    # Valid passwords
    validate_password_strength("ValidPass123")
    validate_password_strength("MySecure99Password")

    # Invalid: Too short
    with pytest.raises(ValueError, match="at least 8 characters"):
        validate_password_strength("Sh0rt")

    # Invalid: No numbers
    with pytest.raises(ValueError, match="at least one number"):
        validate_password_strength("NoNumbersAtAll")

    # Invalid: No letters
    with pytest.raises(ValueError, match="at least one letter"):
        validate_password_strength("1234567890")
