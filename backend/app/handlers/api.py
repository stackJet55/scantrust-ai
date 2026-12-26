"""The HTTP API, behind the function URL."""

from mangum import Mangum

from app.handlers import lambda_settings
from app.main import create_app

handler = Mangum(create_app(lambda_settings()), lifespan="off")
