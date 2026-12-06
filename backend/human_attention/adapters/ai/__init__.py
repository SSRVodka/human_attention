from . import general, openjev


def identity():
    from ...config import ai_module

    active = [ai_module(mode) for mode in ("openjev", "general")]
    return (
        ", ".join(m["mode"] + ":" + m["model"] for m in active if m["mode"] != "off")
        or "off"
    )


def analyze(h, rows):
    return {"general": general.analyze, "openjev": openjev.analyze}[
        rows[0]["context"]["mode"]
    ](h, rows)
