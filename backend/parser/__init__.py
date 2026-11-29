"""Deterministic parser package; exports parse_utterance()."""

from .parser import ParseResult, detect_intent, parse_utterance

__all__ = ["ParseResult", "detect_intent", "parse_utterance"]
