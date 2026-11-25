"""Split page text into chunks with exact character offsets and optional overlap.

Invariant: page_text[c.start:c.end] == c.text for every chunk, so the UI can
highlight a cited chunk inside its page.

Text is split into pieces (sentences; over-long ones are hard-cut), and pieces are
packed greedily into chunks of at most `max_chars`. Each new chunk is seeded with
the previous chunk's trailing pieces, up to `overlap_chars`, so overlap always falls
on sentence boundaries. Common guidance is 10-20% overlap; the default is 15%.
"""
import os
import re
from dataclasses import dataclass
from typing import List, Tuple

MAX_CHARS = 1200
OVERLAP_CHARS = int(os.environ.get("CIV_CHUNK_OVERLAP", 180))  # 15% of MAX_CHARS
MIN_CHARS = 200  # a trailing chunk shorter than this merges into the previous one


@dataclass(frozen=True)
class Chunk:
    start: int
    end: int
    text: str


def _spans(text: str, pattern: str):
    """(start, end) of each non-blank piece between separator matches."""
    pos = 0
    for m in re.finditer(pattern, text):
        if text[pos:m.start()].strip():
            yield pos, m.start()
        pos = m.end()
    if text[pos:].strip():
        yield pos, len(text)


def _pieces(text: str, max_chars: int) -> List[Tuple[int, int]]:
    """Sentences within paragraphs; any sentence longer than max_chars is hard-cut."""
    out = []
    for p_start, p_end in _spans(text, r"\n\s*\n"):
        for s_start, s_end in _spans(text[p_start:p_end], r"(?<=[.!?])\s+"):
            s_start, s_end = p_start + s_start, p_start + s_end
            while s_end - s_start > max_chars:
                out.append((s_start, s_start + max_chars))
                s_start += max_chars
            out.append((s_start, s_end))
    return out


def chunk_page(text: str, max_chars: int = MAX_CHARS,
               overlap_chars: int = OVERLAP_CHARS) -> List[Chunk]:
    if not 0 <= overlap_chars < max_chars:
        raise ValueError("overlap_chars must be >= 0 and < max_chars")
    pieces = _pieces(text, max_chars)
    groups: List[List[int]] = []  # piece indexes per chunk
    current: List[int] = []
    for i, (start, end) in enumerate(pieces):
        if current and end - pieces[current[0]][0] > max_chars:
            groups.append(current)
            # Seed the next chunk with trailing pieces of this one, within the overlap budget.
            seed: List[int] = []
            for j in reversed(current):
                if pieces[current[-1]][1] - pieces[j][0] > overlap_chars:
                    break
                seed.insert(0, j)
            # Drop seed pieces from the front until the new piece fits (guarantees progress).
            while seed and end - pieces[seed[0]][0] > max_chars:
                seed.pop(0)
            current = seed
        current.append(i)
    if current:
        groups.append(current)

    spans = [[pieces[g[0]][0], pieces[g[-1]][1]] for g in groups]
    if len(spans) > 1 and spans[-1][1] - spans[-1][0] < MIN_CHARS:
        last = spans.pop()
        spans[-1][1] = last[1]
    return [Chunk(s, e, text[s:e]) for s, e in spans]
