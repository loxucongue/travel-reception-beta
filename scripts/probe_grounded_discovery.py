"""Isolated discovery-method candidate; all paid calls use the shared ledger."""
import asyncio
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from scripts import probe_internal_language as experiment

language_configuration = experiment.translated_configuration


def grounded_configuration(catalog_id):
    cfg = language_configuration(catalog_id)
    cfg['skills']['discovery']['instructions'] = (
        'Help a guest turn a vague interest into a useful starting point, using catalogue evidence. '
        'Search from what the guest has already expressed and inspect the dimensions needed to explain fit. '
        'Choose a small useful set rather than reciting the catalogue. For each suggestion, connect a verified '
        'feature of that specific option to the guest interest, explain the relevant trade-off, and distinguish '
        'your recommendation from a confirmed product condition. Treat explicit constraints as requirements '
        'and inferred preferences as tentative ranking signals. Practical suitability depends on evidence '
        'about the relevant arrangements; where that evidence is incomplete, offer a provisional direction '
        'and identify the remaining uncertainty. A route outline establishes listed stops, while comfort and '
        'pace require information about transport and accommodation. Use the current answer to help the '
        'guest make progress, then ask only what materially changes the next recommendation. '
        'A suggested option remains a recommendation until the guest chooses it.'
    )
    return cfg


if __name__ == '__main__':
    experiment.translated_configuration = grounded_configuration
    asyncio.run(experiment.main())
