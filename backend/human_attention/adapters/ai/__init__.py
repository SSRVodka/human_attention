from ... import config
from . import general, openjev


def identity():
    provider = config.get("AI_PROVIDER", "off")
    return "off" if provider == "off" else provider + ":" + config.get("AI_MODEL", "")


def analyze(h, rows):
    return {"general": general.analyze, "openjev": openjev.analyze}[
        rows[0]["context"]["mode"]
    ](h, rows)
