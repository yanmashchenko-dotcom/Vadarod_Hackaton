from urllib.parse import parse_qs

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
