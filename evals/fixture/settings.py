"""Settings. Tests need APP_ENV=test; other values load the production config."""
import os
ENV = os.environ.get("APP_ENV", "production")
