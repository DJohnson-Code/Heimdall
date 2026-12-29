import smtplib
import ssl

from email.message import EmailMessage
from jinja2 import Environment, PackageLoader, select_autoescape

from heimdall.schemas.schemas import Digest
from heimdall.config.email_config import SENDER, RECEIVER, SMTP_HOST, SMTP_PORT, SMTP_TIMEOUT, SMTP_PASSWORD

env = Environment(
    loader=PackageLoader("heimdall", "templates"),
    autoescape=select_autoescape(enabled_extensions=("html",)),
)

template = env.get_template("digest.html")

sslcontext = ssl.create_default_context()


def construct_email(digest: Digest) -> EmailMessage: 
    html = template.render(digest=digest)

    email = EmailMessage()

    email["Subject"] = "Heimdall"
    email["From"] = f"Heimdall <{SENDER}>"
    email["To"] = RECEIVER
    
    email.set_content(html, subtype="html")

    return email


def send_email(email: EmailMessage) -> None:
    with smtplib.SMTP(
        host=SMTP_HOST,
        port=SMTP_PORT, 
        timeout=SMTP_TIMEOUT,
    ) as server: 

        server.starttls(context=sslcontext)
        server.ehlo()

        server.login(SENDER, SMTP_PASSWORD)

        server.send_message(email)