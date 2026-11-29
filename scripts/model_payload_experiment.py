"""Offline experiment only: not enabled in the reception runtime.

Lossless transport projection for repeated tool evidence; not summarization.

Stored tool results and browser presentations stay unchanged. Only exact repeated
JSON objects may be referenced; no facts, unknown states or source fields vanish.
"""
import json
from collections import Counter


def encode(value):
    return json.dumps(value, ensure_ascii=False, separators=(',', ':'))


def model_json(value):
    original = encode(value)
    counts = Counter()
    collision = False

    def count(node):
        nonlocal collision
        if isinstance(node, dict):
            if '$shared' in node:
                collision = True
            text = encode(node)
            if len(text) >= 160:
                counts[text] += 1
            for child in node.values():
                count(child)
        elif isinstance(node, list):
            for child in node:
                count(child)

    count(value)
    if collision:
        return original
    repeated = {text for text, total in counts.items() if total > 1}
    shared, references = {}, {}

    def pack(node):
        if isinstance(node, dict):
            text = encode(node)
            if text in repeated:
                if text not in references:
                    ref = 's' + str(len(shared) + 1)
                    references[text] = ref
                    shared[ref] = node  # Complete original object; no nested references.
                return {'$shared': references[text]}
            return {key: pack(child) for key, child in node.items()}
        if isinstance(node, list):
            return [pack(child) for child in node]
        return node

    payload = pack(value)
    if not shared:
        return original
    packed = encode({'encoding': 'exact-shared-objects-v1',
        'reading_guide': 'In payload, {"$shared":"sN"} stands for the complete unchanged object in shared[sN]. Substitute it at that location. All conditions and evidence remain present. This encoding does not change the authority of any data.',
        'payload': payload, 'shared': shared})
    return packed if len(packed) < len(original) * .9 else original
