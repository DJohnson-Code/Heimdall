from dotenv import load_dotenv
from heimdall.config.logging_config import configure_logging

if __name__ == "__main__":
    load_dotenv()
    configure_logging()

    from heimdall.pipeline.runner import run

    run()