from pathlib import Path
from .. import config as runtime
import psycopg
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

DEFAULTS = {
    "github": {
        "enabled": True,
        "topics": "machine-learning, developer-tools",
        "interval": 1800,
    },
    "arxiv": {"enabled": True, "topics": "cs.AI, cs.LG", "interval": 1800},
    "wallpaper": {
        "enabled": True,
        "topics": "",
        "category_how": "",
        "image_api": 3,
        "interval": 1800,
    },
}


def connect():
    return psycopg.connect(
        runtime.get(
            "DATABASE_URL",
            "postgresql://attention:attention-local@localhost:55432/attention",
        ),
        row_factory=dict_row,
    )


def initialize():
    with connect() as c:
        c.execute("SELECT pg_advisory_xact_lock(730510)")
        c.execute(Path(__file__).with_name("schema.sql").read_text())
        for source, config in DEFAULTS.items():
            c.execute(
                "INSERT INTO sources(id,kind,config) VALUES(%s,%s,%s) ON CONFLICT DO NOTHING",
                (source, source, Jsonb(config)),
            )
        from . import budgets

        budgets.initialize(c)
        from ..domain.providers import NAMES
        from .subscriptions import synchronize

        for kind in NAMES:
            c.execute(
                "INSERT INTO providers(kind) VALUES(%s) ON CONFLICT DO NOTHING", (kind,)
            )
            synchronize(c, kind)
