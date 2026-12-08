import bisect
import copy
import re


STYLES = {'MessageEntityBold', 'MessageEntityItalic', 'MessageEntityUnderline',
          'MessageEntityStrike', 'MessageEntitySpoiler', 'MessageEntityCode', 'MessageEntityPre',
          'MessageEntityBlockquote'}


def compile_rules(mode, rules):
    mode = mode or 'line'
    if mode not in ('line', 'snippet'):
        raise ValueError('Selecione o modo de remoção de texto.')
    if not isinstance(rules, str) or len(rules) > 8000:
        raise ValueError('As regras de texto devem ter até 8.000 caracteres.')
    terms = list(dict.fromkeys(part.strip() for part in rules.splitlines() if part.strip()))
    if not terms:
        return None
    choices = '|'.join(re.escape(value) for value in sorted(terms, key=len, reverse=True))
    pattern = rf'^[^\S\r\n]*(?:{choices})[^\r\n]*(?:\r?\n|$)' if mode == 'line' else rf'(?:{choices})'
    return re.compile(pattern, flags=re.IGNORECASE | re.MULTILINE)


def filter_text(value, entities, rules):
    hits = list(rules.finditer(value)) if rules else []
    if not hits:
        return value, entities

    offsets = [0]
    for char in value:
        offsets.append(offsets[-1] + (2 if ord(char) > 0xffff else 1))

    segments = []
    previous = 0
    for match in hits:
        if previous < match.start():
            segments.append((previous, match.start()))
        previous = match.end()
    if previous < len(value):
        segments.append((previous, len(value)))
    result = ''.join(value[start:end] for start, end in segments)
    if not result.strip():
        return '', []

    spans = [(offsets[start], offsets[end]) for start, end in segments]
    starts = [start for start, _ in spans]
    lengths = [0]
    for start, end in spans:
        lengths.append(lengths[-1] + end - start)

    def mapped(pos):
        index = bisect.bisect_right(starts, pos) - 1
        if index < 0:
            return 0
        start, end = spans[index]
        return lengths[index] + min(pos, end) - start

    adjusted = []
    for entity in entities or ():
        start, stop = mapped(entity.offset), mapped(entity.offset + entity.length)
        remaining = stop - start
        if remaining <= 0 or (remaining != entity.length and type(entity).__name__ not in STYLES):
            continue
        updated = copy.copy(entity)
        updated.offset, updated.length = start, remaining
        adjusted.append(updated)
    return result, adjusted
