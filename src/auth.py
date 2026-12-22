import hmac
import os


def password_ok(entered, expected=None):
    """Constant-time check against WILDID_PASSWORD. No password configured -> open (the caller should warn)."""
    expected = os.getenv("WILDID_PASSWORD") if expected is None else expected
    if not expected:
        return True
    return hmac.compare_digest(str(entered or "").encode(), expected.encode())


def password_required():
    return bool(os.getenv("WILDID_PASSWORD"))
