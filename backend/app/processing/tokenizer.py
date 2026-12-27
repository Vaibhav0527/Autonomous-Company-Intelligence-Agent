"""Model-aware token estimation and semantic context-preserving chunking."""

from dataclasses import dataclass


@dataclass(frozen=True)
class TokenEstimate:
    """Token count result with explicit approximation labeling."""

    tokens: int
    method: str
    is_approximate: bool


_TIKTOKEN_AVAILABLE: bool | None = None


def _try_tiktoken_count(text: str, model: str | None) -> TokenEstimate | None:
    """Attempt local tiktoken encoding without triggering network downloads."""
    global _TIKTOKEN_AVAILABLE
    if _TIKTOKEN_AVAILABLE is False:
        return None
    try:
        import tiktoken

        if model and model.startswith(("gpt-", "o1", "o3", "o4")):
            enc = tiktoken.encoding_for_model(model)
            _TIKTOKEN_AVAILABLE = True
            return TokenEstimate(
                tokens=len(enc.encode(text)),
                method=f"tiktoken:{enc.name}",
                is_approximate=False,
            )
        enc = tiktoken.get_encoding("cl100k_base")
        _TIKTOKEN_AVAILABLE = True
        return TokenEstimate(
            tokens=len(enc.encode(text)),
            method="tiktoken:cl100k_base (approx)",
            is_approximate=True,
        )
    except Exception:
        _TIKTOKEN_AVAILABLE = False
        return None


def estimate_tokens(text: str, model: str | None = None) -> TokenEstimate:
    """Estimate token count, using model-aware tiktoken if locally cached or char/4 fallback."""
    if not text:
        return TokenEstimate(tokens=0, method="approximate_char4", is_approximate=True)

    tiktoken_est = _try_tiktoken_count(text, model)
    if tiktoken_est is not None:
        return tiktoken_est

    approx = max(1, (len(text) + 3) // 4)
    return TokenEstimate(tokens=approx, method="approximate_char4", is_approximate=True)


def _fit_prefix_by_binary_search(
    prefix_base: str,
    candidate: str,
    max_tokens: int,
    model: str | None,
) -> str:
    """Return the longest word/char prefix of candidate that fits within max_tokens."""
    sep = "\n\n" if prefix_base else ""
    words = candidate.split()
    if len(words) > 1:
        lo, hi = 0, len(words)
        best = ""
        while lo <= hi:
            mid = (lo + hi) // 2
            piece = " ".join(words[:mid])
            combined = f"{prefix_base}{sep}{piece}" if piece else prefix_base
            if estimate_tokens(combined, model).tokens <= max_tokens:
                best = piece
                lo = mid + 1
            else:
                hi = mid - 1
        if best:
            return best

    # Single unbroken token/word fallback: shrink by characters.
    lo, hi = 0, len(candidate)
    best = ""
    while lo <= hi:
        mid = (lo + hi) // 2
        piece = candidate[:mid]
        combined = f"{prefix_base}{sep}{piece}" if piece else prefix_base
        if estimate_tokens(combined, model).tokens <= max_tokens:
            best = piece
            lo = mid + 1
        else:
            hi = mid - 1
    return best


def _split_lines_within_budget(
    prefix_base: str,
    paragraph: str,
    max_tokens: int,
    model: str | None,
) -> str:
    """Fit as many whole lines (or words) of an oversized paragraph as fit in max_tokens."""
    sep = "\n\n" if prefix_base else ""
    lines = [ln.strip() for ln in paragraph.splitlines() if ln.strip()]
    if len(lines) > 1:
        kept_lines: list[str] = []
        for ln in lines:
            candidate_block = "\n".join([*kept_lines, ln])
            combined = f"{prefix_base}{sep}{candidate_block}"
            if estimate_tokens(combined, model).tokens <= max_tokens:
                kept_lines.append(ln)
            else:
                if not kept_lines:
                    fitted = _fit_prefix_by_binary_search(prefix_base, ln, max_tokens, model)
                    if fitted:
                        kept_lines.append(fitted)
                break
        return "\n".join(kept_lines)

    # If previous paragraphs are already kept, only split this paragraph on sentence
    # boundaries so we don't chop a new paragraph mid-sentence.
    if prefix_base:
        import re

        sentences = [s.strip() for s in re.split(r"(?<=[.!?])\s+", paragraph) if s.strip()]
        if len(sentences) > 1:
            kept_sentences: list[str] = []
            for sent in sentences:
                candidate_block = " ".join([*kept_sentences, sent])
                combined = f"{prefix_base}{sep}{candidate_block}"
                if estimate_tokens(combined, model).tokens <= max_tokens:
                    kept_sentences.append(sent)
                else:
                    break
            return " ".join(kept_sentences)
        return ""

    return _fit_prefix_by_binary_search(prefix_base, paragraph, max_tokens, model)


def chunk_text_semantically(
    text: str,
    max_tokens: int,
    *,
    model: str | None = None,
) -> tuple[list[str], bool]:
    """Select semantic paragraph chunks up to max_tokens, counting all separators.

    Returns (kept_chunks, truncated).
    """
    if max_tokens < 0:
        raise ValueError("max_tokens cannot be negative.")
    if not text or max_tokens == 0:
        return ([], bool(text))

    paragraphs = [p.strip() for p in text.split("\n\n") if p.strip()]
    kept: list[str] = []
    truncated = False

    for para in paragraphs:
        current_text = "\n\n".join(kept)
        candidate_text = f"{current_text}\n\n{para}" if current_text else para
        if estimate_tokens(candidate_text, model).tokens <= max_tokens:
            kept.append(para)
            continue

        # Try fitting a semantic sub-chunk of this paragraph into the remaining budget.
        partial = _split_lines_within_budget(current_text, para, max_tokens, model)
        if partial:
            kept.append(partial)
        truncated = True
        break

    return kept, truncated
