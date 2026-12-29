"""Deterministic parser package; exports parse_utterance()."""

from .parser import MAX_ITEMS, ParseResult, TooManyItems, detect_intent, parse_utterance

__all__ = ["MAX_ITEMS", "ParseResult", "TooManyItems", "detect_intent", "parse_utterance"]
