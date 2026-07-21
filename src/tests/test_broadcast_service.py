import pytest

from src.services.broadcast_service import BroadcastValidationError, validate_buttons


def test_broadcast_buttons_accept_https_urls_and_ignore_empty_rows():
    assert validate_buttons([
        {"text": "Open app", "url": "https://example.com/app"},
        {"text": "", "url": ""},
    ]) == [{"text": "Open app", "url": "https://example.com/app"}]


@pytest.mark.parametrize("buttons", [
    [{"text": "Missing URL", "url": ""}],
    [{"text": "Bad URL", "url": "javascript:alert(1)"}],
    [{"text": "1", "url": "https://a.example"}] * 4,
])
def test_broadcast_buttons_reject_invalid_or_excessive_actions(buttons):
    with pytest.raises(BroadcastValidationError):
        validate_buttons(buttons)
