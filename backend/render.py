"""Readback text, Hindi number words, WhatsApp receipt.

`to_hindi_words` spells rupee amounts in Devanagari for hi-IN speech
synthesis; `readback` builds a ~10 second confirmation; `receipt_text`
builds the bilingual WhatsApp message and `wa_url` the click-to-chat link.
"""

from __future__ import annotations

import re
import urllib.parse
from datetime import datetime
from typing import Optional

from .parser.lexicon import gloss
from .parser.numbers import DEVANAGARI_SPELLINGS, HINDI_ROMAN_SPELLINGS

HI_0_99: list[str] = [DEVANAGARI_SPELLINGS[n][0] for n in range(100)]
ROMAN_0_99: list[str] = [HINDI_ROMAN_SPELLINGS[n][0] for n in range(100)]
_HI_SCALES = {"crore": "करोड़", "lakh": "लाख", "hazaar": "हज़ार", "sau": "सौ"}
_HI_MONTHS = ["जनवरी", "फ़रवरी", "मार्च", "अप्रैल", "मई", "जून", "जुलाई", "अगस्त",
              "सितंबर", "अक्टूबर", "नवंबर", "दिसंबर"]
_EN_MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]
_HI_TOD = {"subah": "सुबह", "dopahar": "दोपहर", "shaam": "शाम", "raat": "रात"}
MAX_SPOKEN_ITEMS = 3
MAX_SPOKEN_WORDS = 35
SEP = "━━━━━━━━━━"


def _split_indian(n: int) -> list[tuple[int, str]]:
    """Split n into (value, scale) parts: crore, lakh, hazaar, sau, units."""
    crore, n = divmod(n, 10_000_000)
    lakh, n = divmod(n, 100_000)
    hazaar, n = divmod(n, 1000)
    sau, units = divmod(n, 100)
    parts = [(crore, "crore"), (lakh, "lakh"), (hazaar, "hazaar"), (sau, "sau"), (units, "")]
    return [(v, s) for v, s in parts if v]


def to_hindi_words(n: int) -> str:
    """Devanagari words, e.g. 18500 -> 'अठारह हज़ार पाँच सौ'. 100 crore is 'एक सौ करोड़'."""
    if n < 0:
        raise ValueError("amount out of range")
    if n == 0:
        return HI_0_99[0]
    words = []
    for value, scale in _split_indian(n):
        words.append(HI_0_99[value] if value < 100 else to_hindi_words(value))
        if scale:
            words.append(_HI_SCALES[scale])
    return " ".join(words)


def to_roman_words(n: int) -> str:
    """Roman Hinglish equivalent, e.g. 18500 -> 'atharah hazaar paanch sau'."""
    if n < 0:
        raise ValueError("amount out of range")
    if n == 0:
        return ROMAN_0_99[0]
    words = []
    for value, scale in _split_indian(n):
        words.append(ROMAN_0_99[value] if value < 100 else to_roman_words(value))
        if scale:
            words.append(scale)
    return " ".join(words)


def format_inr(n: int) -> str:
    """Indian digit grouping with the rupee sign: 118500 -> '₹1,18,500'."""
    sign = "-" if n < 0 else ""
    digits = str(abs(n))
    if len(digits) > 3:
        head, tail = digits[:-3], digits[-3:]
        groups = []
        while len(head) > 2:
            groups.insert(0, head[-2:])
            head = head[:-2]
        if head:
            groups.insert(0, head)
        digits = ",".join(groups + [tail])
    return f"{sign}₹{digits}"


def _date_parts(info: Optional[dict]) -> Optional[tuple[datetime, Optional[str]]]:
    if not info:
        return None
    dt = datetime.fromisoformat(info["iso"])
    tod = info["display"].split(", ")[-1] if info["display"].count(", ") >= 2 else None
    return dt, tod


def _date_roman(info: Optional[dict]) -> Optional[str]:
    parts = _date_parts(info)
    if not parts:
        return None
    dt, tod = parts
    text = f"{dt.day} {_EN_MONTHS[dt.month - 1]}"
    return f"{text} {tod}" if tod else text


def _date_hindi(info: Optional[dict]) -> Optional[str]:
    parts = _date_parts(info)
    if not parts:
        return None
    dt, tod = parts
    text = f"{HI_0_99[dt.day]} {_HI_MONTHS[dt.month - 1]}"
    return f"{text} {_HI_TOD.get(tod, tod)}" if tod else text


def _deadline_info(state: dict, aux: dict) -> Optional[dict]:
    if not state.get("deadline"):
        return None
    if aux.get("deadline_iso"):
        return {"iso": aux["deadline_iso"], "display": state["deadline"], "phrase": ""}
    return None


def readback(state: dict, aux: dict) -> dict:
    """About ten seconds of confirmation: tts_text (Devanagari) and display_text (Roman).

    Stays within MAX_SPOKEN_WORDS: first the deadline phrase is shortened, then
    fewer items are named (the rest are summarised as "aur N aur kaam"), and
    finally only the item count is spoken. Very large amounts can still exceed it.
    """
    attempts = [(MAX_SPOKEN_ITEMS, False)] + [(n, True) for n in range(MAX_SPOKEN_ITEMS, -1, -1)]
    result = {}
    for max_items, short in attempts:
        result = _readback(state, aux, max_items, short)
        if len(result["tts_text"].split()) <= MAX_SPOKEN_WORDS:
            break
    return result


def _readback(state: dict, aux: dict, max_items: int, short_deadline: bool) -> dict:
    items = [it for it in state["work_items"] if it["status"] != "removed"]
    removed = [it["item"] for it in state["work_items"] if it["status"] == "removed"]
    shown = items[:max_items]
    extra = len(items) - len(shown)
    client = state.get("client_name") or ""

    ro_items = " aur ".join(it["item"] for it in shown) or "abhi koi kaam nahi"
    hi_items = " और ".join(gloss(it["item"])["hi"] for it in shown) or "अभी कोई काम नहीं"
    if max_items == 0 and items:
        ro_items, hi_items, extra, removed = f"{len(items)} kaam", f"{len(items)} काम", 0, []
    if extra:
        ro_items += f" aur {extra} aur kaam"
        hi_items += f" और {extra} और काम"
    ro, hi = [], []
    ro.append(f"{client}, kaam: {ro_items}." if client else f"Kaam: {ro_items}.")
    hi.append(f"{client}, काम: {hi_items}।" if client else f"काम: {hi_items}।")
    for name in removed[:2]:
        ro.append(f"{name} hata diya gaya.")
        hi.append(f"{gloss(name)['hi']} हटा दिया गया।")

    total = state.get("current_total")
    if total is None:
        ro.append("Kul abhi tay nahi.")
        hi.append("कुल अभी तय नहीं।")
    else:
        ro.append(f"Kul {to_roman_words(total)} rupaye.")
        hi.append(f"कुल {to_hindi_words(total)} रुपये।")

    adv = state.get("advance_due")
    adv_ro, adv_hi = _date_roman(aux.get("advance_due_by")), _date_hindi(aux.get("advance_due_by"))
    if adv is None:
        ro.append("Advance tay nahi.")
        hi.append("एडवांस तय नहीं।")
    elif adv == 0:
        ro.append("Advance nahi.")
        hi.append("एडवांस नहीं।")
    else:
        ro.append(f"Advance {to_roman_words(adv)} rupaye" + (f", {adv_ro} tak." if adv_ro else "."))
        hi.append(f"एडवांस {to_hindi_words(adv)} रुपये" + (f", {adv_hi} तक।" if adv_hi else "।"))

    dl = _deadline_info(state, aux)
    if dl:
        ro.append(f"Deadline {_date_roman(dl)}.")
        hi.append(f"डेडलाइन {_date_hindi(dl)}।")
    elif state.get("deadline"):
        ro.append(f"Deadline {state['deadline']}.")
        hi.append(f"डेडलाइन {state['deadline']}।")
    elif short_deadline:
        ro.append("Deadline tay nahi.")
        hi.append("डेडलाइन तय नहीं।")
    else:
        ro.append("Deadline abhi tay nahi hai.")
        hi.append("डेडलाइन अभी तय नहीं है।")
    ro.append("Kya yeh sahi hai?")
    hi.append("क्या यह सही है?")
    return {"lang": "hi-IN", "tts_text": " ".join(hi), "display_text": " ".join(ro)}


def _item_line(it: dict) -> str:
    label = f"{it['item']} / {gloss(it['item'])['hi']}" if gloss(it["item"])["hi"] != it["item"] \
        else it["item"]
    if it["status"] == "removed":
        return f"• ~{it['item']}~ — ✖ hata diya / removed"
    if it["status"] == "added":
        amount = f"➕ {format_inr(it['delta_amount'])} " if it["delta_amount"] else "➕ "
        return f"• {label} — {amount}(naya / new)"
    return f"• {label} — wahi / unchanged"


def receipt_text(state: dict, aux: dict, version: int, ref: str) -> str:
    """Bilingual WhatsApp receipt using *bold* and ~strike~ markup."""
    lines = [f"✅ *PakkaBol — Pakka Deal* (V{version})"]
    lines.append(f"👤 {state.get('client_name') or 'Client ka naam nahi'}")
    lines.append(SEP)
    lines.append("Kaam / काम:")
    lines += [_item_line(it) for it in state["work_items"]] or ["• ⚠ koi kaam nahi / none"]

    prev, cur = state.get("previous_total"), state.get("current_total")
    if cur is None:
        lines.append("Kul / कुल: ⚠ tay nahi hua / not set")
    elif prev is not None and prev != cur:
        lines.append(f"Kul / कुल: ~{format_inr(prev)}~ → *{format_inr(cur)}*")
    else:
        lines.append(f"Kul / कुल: *{format_inr(cur)}*")
    if prev is not None and cur is not None:
        attributed = prev + sum(it["delta_amount"] for it in state["work_items"])
        if attributed != cur:
            change = cur - prev
            lines.append(f"Kul badlav / कुल बदलाव: {'+' if change >= 0 else '-'}"
                         f"{format_inr(abs(change))}")

    adv = state.get("advance_due")
    due = (aux.get("advance_due_by") or {}).get("display")
    if adv is None:
        lines.append("Advance / अग्रिम: ⚠ tay nahi hua / not set")
    elif adv == 0:
        lines.append("Advance / अग्रिम: ₹0 (nahi / none)")
    else:
        lines.append(f"Advance / अग्रिम: {format_inr(adv)}" + (f" — {due} tak" if due else ""))
    if state.get("deadline"):
        lines.append(f"Deadline / समय सीमा: {state['deadline']}")
    else:
        lines.append("Deadline / समय सीमा: ⚠ tay nahi hua / not set")
    lines.append(SEP)
    lines.append('Sahi ho to "Haan, pakka" likhein. / Reply "Yes, confirmed".')
    lines.append(f"Ref: {ref}")
    return "\n".join(lines)


def clean_phone(phone: Optional[str]) -> Optional[str]:
    """Return a valid 10-digit Indian mobile number, or None."""
    if not phone:
        return None
    digits = re.sub(r"\D", "", phone)
    if len(digits) == 12 and digits.startswith("91"):
        digits = digits[2:]
    return digits if len(digits) == 10 else None


def wa_url(text: str, phone: Optional[str] = None) -> str:
    """https://wa.me/[91<phone>]?text=<urlencoded receipt>."""
    valid = clean_phone(phone)
    return "https://wa.me/" + ("91" + valid if valid else "") + "?text=" + \
        urllib.parse.quote(text, safe="")
