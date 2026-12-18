"""Opt a new rehearsal into declared display languages without changing product grants."""


def apply_locales(config):
    config.setdefault('locale_resources', {
        'zh': {'name': '中文', 'source': 'existing Chinese catalogue and rendering contracts'},
        'en': {'name': 'English', 'source': 'existing English catalogue and rendering contracts'},
    })
    return config
