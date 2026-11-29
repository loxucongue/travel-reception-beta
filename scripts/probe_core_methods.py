"""Diagnostic: expose the small core method set without forcing tool calls."""
import asyncio
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from scripts import probe_internal_language as experiment
from scripts.probe_grounded_discovery import grounded_configuration

translated_prompt = experiment.translated_prompt


def core_method_prompt(snapshot, mode):
    return translated_prompt(snapshot, mode) + '\n' + json.dumps({
        'core_consultation_methods': snapshot['config']['skills']
    }, ensure_ascii=False)


if __name__ == '__main__':
    experiment.translated_configuration = grounded_configuration
    experiment.translated_prompt = core_method_prompt
    asyncio.run(experiment.main())
