import os

SENDER = os.environ.get("SENDER", "")
RECEIVER = os.environ.get("RECEIVER", "")
SMTP_PASSWORD = os.environ.get("SMTP_PASSWORD", "")

SMTP_HOST = "smtp.gmail.com"
SMTP_PORT = 587
SMTP_TIMEOUT = 15
