"""Run the packaged Alembic migrations using runtime database settings."""
import os

from alembic import command
from alembic.config import Config
from sqlalchemy.engine import URL

url = URL.create("postgresql+psycopg2", username=os.environ["POSTGRES_USERNAME"],
                 password=os.environ["POSTGRES_PASSWORD"], host=os.environ["POSTGRES_HOST"],
                 port=int(os.environ["POSTGRES_PORT"]), database=os.environ["POSTGRES_MAIN_DATABASE"])
config = Config()
config.set_main_option("script_location", "alembic")
config.set_main_option("sqlalchemy.url", url.render_as_string(hide_password=False).replace("%", "%%"))
command.upgrade(config, "head")
