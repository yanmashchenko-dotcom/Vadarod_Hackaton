from unittest.mock import patch
from urllib.parse import parse_qs

import httpx
import pytest

from app.config import Settings
from app.services import notify, send_sms


def test_sms_is_opt_in_and_sends_the_code_through_twilio(monkeypatch):
    settings = Settings(
        _env_file=None,
        owner_phone="+375291234567",
        twilio_account_sid="AC" + "0" * 32,
        twilio_api_key_sid="SK" + "0" * 32,
        twilio_api_key_secret="test-secret",
        twilio_messaging_service_sid="MG" + "0" * 32,
    )
    assert "sms" not in settings.configured_otp_channels

    settings.otp_channels = "sms"
    with pytest.raises(notify.NotifyNotConfigured):
        notify.send_code(settings.model_copy(update={"twilio_api_key_secret": ""}), "012345", 1)

    class TwilioResponse:
        status = 201

        def read(self, _size):
            return b'{"sid":"SM00000000000000000000000000000000","status":"queued"}'

    class TwilioConnection:
        def __init__(self, host, timeout):
            assert host == "api.twilio.com" and timeout == 15

        def request(self, method, path, body, headers):
            assert method == "POST"
            assert path == f"/2010-04-01/Accounts/{settings.twilio_account_sid}/Messages.json"
            assert headers["Authorization"].startswith("Basic ")
            assert parse_qs(body.decode("ascii")) == {
                "To": [settings.owner_phone],
                "MessagingServiceSid": [settings.twilio_messaging_service_sid],
                "Body": ["Ваш код: 012345"],
            }

        def getresponse(self):
            return TwilioResponse()

        def close(self):
            pass

    monkeypatch.setattr(send_sms.http.client, "HTTPSConnection", TwilioConnection)
    assert notify.send_code(settings, "012345", 1) == [
        {"channel": "sms", "recipient": "+***4567", "status": "sent"},
    ]


@pytest.mark.parametrize(("failures", "attempts", "sent"), [
    ([httpx.ConnectError("unreachable")], 2, True),
    ([httpx.ConnectTimeout("timeout")], 2, True),
    ([httpx.ConnectError("unreachable")] * 2, 2, False),
    ([httpx.ReadTimeout("timeout")], 1, False),
])
def test_telegram_retries_only_connection_failures(failures, attempts, sent):
    settings = Settings(
        _env_file=None, otp_channels="telegram", telegram_bot_token="test-token", telegram_chat_id="12345678",
    )

    with patch.object(httpx, "post", side_effect=[*failures, httpx.Response(200)]) as post:
        if sent:
            assert notify.send_code(settings, "012345", 1) == [
                {"channel": "telegram", "recipient": "t***5678", "status": "sent"},
            ]
            assert post.call_args_list[0] == post.call_args_list[1]
        else:
            with pytest.raises(notify.NotifyError, match="Попробуйте ещё раз"):
                notify.send_code(settings, "012345", 1)

    assert post.call_count == attempts
