"""Entry points for AWS Lambda: api, worker and maintenance.

Every function runs the same image and names one of these modules. Each module prepares its parts
while it is imported, because Lambda gives a function more processor time then.
"""

from collections.abc import Callable
from typing import Any

from app.config import Settings
from app.security.redaction import describe_error
from app.services.events import own_lines_only


class InvocationFailed(Exception):
    """Counts as a failed invocation. Lambda logs this text, so it holds no original message."""


def lambda_settings() -> Settings:
    own_lines_only()
    settings = Settings.from_env()
    if settings.worker_mode != "lambda":
        raise ValueError("AWS Lambda functions need WORKER_MODE=lambda")
    return settings


def contained(step: Callable[[Any], dict]) -> Callable[[Any, Any], dict]:
    def handler(event: Any, context: Any) -> dict:
        try:
            return step(event)
        except Exception as error:
            raise InvocationFailed(describe_error(error)) from None

    return handler
