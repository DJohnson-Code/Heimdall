from email.message import EmailMessage
from unittest.mock import patch

from heimdall.delivery.email_service import send_email, sslcontext

import pytest, logging


def test_send_email_success(caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.INFO)

    test_email = EmailMessage()

    test_email["Subject"] = "Test Subject"
    test_email["From'"] = "sender@example.com"
    test_email["To"] = "receiver@example.com"

    test_email.set_content("Test email content", subtype="html")

    with patch("heimdall.delivery.email_service.smtplib.SMTP") as mock_smtp:
        with patch.multiple(
                "heimdall.delivery.email_service",
                SENDER="sender",
                SMTP_PASSWORD="password",
        ):

            send_email(test_email)

            mock_server = mock_smtp.return_value.__enter__.return_value

            mock_server.starttls.assert_called_once_with(context=sslcontext)
            mock_server.ehlo.assert_called_once_with()
            mock_server.login.assert_called_once_with("sender", "password")
            mock_server.send_message.assert_called_once_with(test_email)
        assert "Sending email" in caplog.messages
        assert "SMTP accepted" in caplog.messages


def test_send_email_connection_fail(
    caplog: pytest.LogCaptureFixture,
) -> None:

    test_email = EmailMessage()

    with patch("heimdall.delivery.email_service.smtplib.SMTP") as mock_smtp:
        mock_smtp.side_effect = OSError("Connection failed")

        with pytest.raises(OSError, match="Connection failed"):
            send_email(test_email)
        assert "Failed to send email" in caplog.messages
