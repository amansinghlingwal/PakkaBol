# PakkaBol — Claude Code Master Prompt

You are building **PakkaBol** from scratch in an empty repo. It is a voice-first micro-agreement and scope-tracking web app (PWA) for Indian vendors, contractors, tailors, event vendors and freelancers who negotiate in code-switched Hinglish. It is a submission for the Scaler × Wispr Flow "India Runs on Voice" hackathon (Round 2, theme: Livelihoods and small business).

Do not ask me questions. Where this document is silent, choose the simplest option, and note the choice in the README under "Decisions". Build in the order given in section 10. Do not commit anything.

---

## 0. Hard constraints (violating any of these fails the submission)

1. **Zero-key boot.** `git clone` then `docker compose up --build` must work with **no `.env` file and no API keys**. The full flow (speak/dictate, parse, V1→V2 card, voice edit/undo, Hindi readback, WhatsApp link) must work offline and with no network calls at runtime.
2. **Deterministic core.** All parsing is done by custom Python in `backend/parser/`. No ML libraries, no NLP packages, no LLM calls on the default path. The parser package must contain at least 400 lines of real logic across its modules (no padding, no generated boilerplate).
3. **Optional LLM.** If `GEMINI_API_KEY` is set, an LLM may enhance parsing (section 5.9). If it is absent, the app runs in deterministic mode and the UI shows exactly this status pill text: `Running in Offline Deterministic Mode (Optional LLM key not set)`.
4. **Single-command Docker.** Provide `Dockerfile`, `docker-compose.yml` (publishing `3000:3000`), `.env.example` with placeholders only. `http://localhost:3000` must load the app. `docker-compose.yml` must **not** use `env_file:` (it fails when `.env` is missing). Use `environment: GEMINI_API_KEY: ${GEMINI_API_KEY:-}` instead.
5. **Stack.** Python 3.11, FastAPI, stdlib `sqlite3` (no ORM). Frontend is plain HTML5 / CSS3 / vanilla JS (no framework, no bundler, no npm). **No external URLs at runtime**: no CDN scripts, no Google Fonts, no remote images. The only external link in the product is `https://wa.me/`.
6. **Original code.** No starter templates. Keep modules small and readable, with docstrings on every public function.
7. Python dependencies (in `backend/requirements.txt`): `fastapi`, `uvicorn[standard]`, `pydantic>=2`, `pytest`, `httpx` (for the test client). Nothing else. Use the standard library for Gemini calls (`urllib.request`).

---

## 1. Directory tree (create exactly this)

```
pakkabol/
├── docker-compose.yml
├── Dockerfile
├── .dockerignore
├── .env.example
├── README.md
├── backend/
│   ├── __init__.py
│   ├── main.py               # FastAPI app, routes, static mount
│   ├── models.py             # Pydantic models (state, request, response)
│   ├── store.py              # SQLite event log + hash chain
│   ├── engine.py             # Orchestrator: intent -> parse -> transition -> persist
│   ├── transitions.py        # V1->V2 diff, patch application, undo/redo, invariants
│   ├── render.py             # Readback text, Hindi number words, WhatsApp receipt
│   ├── llm.py                # Optional Gemini enhancer + validator guard
│   ├── parser/
│   │   ├── __init__.py       # exports parse_utterance()
│   │   ├── normalize.py      # Devanagari -> Roman lexicon, filler stripping, tokenizer
│   │   ├── numbers.py        # Hindi/English number words + INR amounts
│   │   ├── dates.py          # Relative Indian dates, weekdays, time of day
│   │   ├── phonetic.py       # Indic Soundex + edit distance + name/item matching
│   │   ├── lexicon.py        # Keyword tables, item gloss table (Hinglish -> Hindi/English)
│   │   └── parser.py         # Slot extraction, intent detection, patch grammar
│   └── tests/
│       ├── test_numbers.py
│       ├── test_dates.py
│       ├── test_phonetic.py
│       ├── test_parser.py
│       └── test_flow.py      # End-to-end via FastAPI TestClient on a temp DB
└── frontend/
    ├── index.html
    ├── styles.css
    ├── app.js                # State, API calls, wiring
    ├── speech.js             # SpeechRecognition + speechSynthesis wrappers
    ├── card.js               # Commitment card rendering
    ├── receipt.js            # Receipt image (canvas) + copy helpers
    ├── sw.js                 # Service worker (app shell cache)
    ├── manifest.webmanifest
    └── icons/icon.svg        # Single maskable SVG icon
```

`main.py` serves `frontend/` at `/` using `StaticFiles(html=True)`, resolved relative to `__file__` (not the working directory), and mounts the API under `/api`.

---

## 2. Docker files

**Dockerfile**: `python:3.11-slim`; `ENV PYTHONUNBUFFERED=1 DB_PATH=/data/pakkabol.db`; copy `backend/requirements.txt`, `pip install --no-cache-dir -r`; copy `backend/` and `frontend/`; `mkdir -p /data`; `EXPOSE 3000`; `HEALTHCHECK` using `python -c "import urllib.request;urllib.request.urlopen('http://localhost:3000/api/health')"`; `CMD ["uvicorn","backend.main:app","--host","0.0.0.0","--port","3000"]`.

**docker-compose.yml**: one service `pakkabol`, `build: .`, `ports: ["3000:3000"]`, `environment` with `GEMINI_API_KEY: ${GEMINI_API_KEY:-}` and `GEMINI_MODEL: ${GEMINI_MODEL:-gemini-2.5-flash}`, a named volume `pakkabol-data:/data`, `restart: unless-stopped`.

**.env.example**: `GEMINI_API_KEY=` (blank, commented "optional"), `GEMINI_MODEL=gemini-2.5-flash`. State in a comment that the app runs fine without any of these.

If `/data` is not writable, `store.py` falls back to `./pakkabol.db` and logs a warning. It must never crash on boot.

---

## 3. Data model

### 3.1 Commitment state (the strict JSON schema)

`state` has **exactly** these seven fields. Nothing else goes inside it.

```json
{
  "client_name": "Ramesh ji",
  "work_items": [
    { "item": "Poore ghar ki wiring", "status": "unchanged", "delta_amount": 0 },
    { "item": "Balcony ki wiring",    "status": "added",     "delta_amount": 3500 }
  ],
  "previous_total": 15000,
  "current_total": 18500,
  "advance_due": 5000,
  "deadline": "",
  "missing_fields": ["deadline"]
}
```

Types and defaults: `client_name` string (`""` if unknown); `work_items` array; `status` is one of `"added" | "removed" | "unchanged"`; `delta_amount` integer INR (positive for added, negative for removed, 0 for unchanged); `previous_total`, `current_total`, `advance_due` are integer INR or `null` if unknown; `deadline` is a human display string such as `"Mon, 30 Nov 2026"` (`""` if unknown); `missing_fields` is derived (rule I3).

Validate with Pydantic v2 (`extra="forbid"`).

### 3.2 Auxiliary data (sibling of `state`, never inside it)

```json
{
  "advance_due_by": { "iso": "2026-11-28T18:00:00+05:30", "display": "Sat, 28 Nov 2026, shaam", "phrase": "kal sham" },
  "deadline_iso": null,
  "item_amount_derived": { "Balcony ki wiring": true }
}
```

`advance_due_by` is the date by which the advance must be paid. It is **not** the job deadline. A date attached to the advance goes to `advance_due_by`. A date attached to the work goes to `state.deadline`. `item_amount_derived[item] = true` means the amount was computed from totals and can be recomputed on a total patch.

### 3.3 SQLite schema (`store.py`)

```sql
CREATE TABLE IF NOT EXISTS deals (
  id TEXT PRIMARY KEY, client_name TEXT, created_at TEXT, updated_at TEXT);
CREATE TABLE IF NOT EXISTS events (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  deal_id TEXT NOT NULL, version INTEGER NOT NULL, revision INTEGER NOT NULL,
  intent TEXT NOT NULL, transcript TEXT NOT NULL,
  state_json TEXT NOT NULL, aux_json TEXT NOT NULL,
  prev_hash TEXT NOT NULL, hash TEXT NOT NULL,
  undone INTEGER NOT NULL DEFAULT 0, created_at TEXT NOT NULL);
```

- **Version** increments only on `new_deal` / `scope_change`. **Revision** increments on `patch` events within a version (so a spoken correction does not create a fake V3).
- **Hash chain (tamper-evident):** `hash = sha256(prev_hash + canonical_json(state) + canonical_json(aux))`, where canonical JSON uses sorted keys and no whitespace. The first event's `prev_hash` is 64 zeros. The receipt "ref" is `PB-` + the first 8 hex chars of the current event hash, uppercased.
- **Current state** of a deal is the latest event with `undone = 0`.
- **Baseline for the diff** is the latest non-undone event of `version - 1`. If none exists, the baseline is `null`.
- IDs: `d_` + 6 random lowercase alphanumerics.

---

## 4. State-transition rules

Intent is detected by `parser.detect_intent()` (section 5.7) and applied by `transitions.py`.

**T1 `new_deal`** (no active deal, or the client name does not match any existing deal). Create the deal and V1. All items get `status="added"`, and `delta_amount` is the item's own amount if stated, otherwise 0. `previous_total = null`.
- *Implied baseline:* if the utterance contains a previous-total marker ("pehle N bola tha", "earlier N") and no deal exists, first write V1 (intent `implied_baseline`) with one item `"Pehle ka kaam"` (`unchanged`, `delta 0`) and `current_total = N`, then apply the rest of the utterance as T2 on top of it. The Ramesh sample depends on this.

**T2 `scope_change`** (active deal, or a client name matching an existing deal, plus new or removed items, or a new total with a scope word). Create version `n+1`:
1. Carry over every item from the baseline except those with `status="removed"` (they are dropped), and set their status to `unchanged`, `delta 0`.
2. Items with an add-trigger become `added` with `delta_amount > 0`. Items with a remove-trigger (matched phonetically against carried items, threshold 0.80) become `removed` with `delta_amount = -(their last known amount)` or `0` if unknown.
3. `previous_total = baseline.current_total`.
4. Scalar fields not mentioned (advance, deadline, `advance_due_by`) carry over. Mentioned ones override.
5. If the utterance gives a total, that is `current_total`. Otherwise, if all deltas are known, `current_total = previous_total + Σ deltas`.
6. **Derived delta rule:** if `previous_total` and `current_total` are both known and exactly one `added` item has no explicit amount, then `delta = current_total − previous_total − Σ(other deltas)`, and set `item_amount_derived[item] = true`.
7. If two or more added items have no amounts, set each `delta_amount = 0` and emit warning `DELTA_UNATTRIBUTED`. The card shows a single line "Kul badlav +₹X".

**T3 `patch`** (active deal and a patch grammar match from section 5.8). Same version, `revision + 1`. Apply only the fields the patch touches. Everything else is copied untouched. Statuses and diff stay relative to the same baseline. Total patch special case: if `current_total` is patched and exactly one `added` item has `item_amount_derived = true`, recompute that item's delta (derived delta rule). Otherwise keep deltas and emit `DELTA_UNATTRIBUTED` if the invariant I1 breaks.

**T4 `undo` / `redo`.** Undo marks the latest non-undone event `undone = 1`. Redo clears the flag on the most recently undone event. Undoing the only event of a deal returns `state = null` and the UI shows the empty state. A new event after an undo permanently deletes the undone events of that deal (standard linear history).

**T5 `no_change`.** If the parser extracts nothing, return HTTP 200 with the unchanged state, `intent="no_change"`, and warning `NOTHING_UNDERSTOOD`. Never return 500 for bad language input.

**Invariants (checked in `transitions.validate()` after every transition):**
- **I1:** if `previous_total` is not null and all deltas are attributed, then `current_total == previous_total + Σ delta_amount`. On violation, emit `TOTAL_MISMATCH` and trust the explicitly spoken total.
- **I2:** money is whole rupees (round paise half-up). `current_total`, `advance_due` ≥ 0.
- **I3:** `missing_fields` is recomputed from state every time, never stored independently. Keys: `client_name` (if `""`), `work_items` (if empty), `current_total` (if null), `advance_due` (if null), `deadline` (if `""`). "Advance nahi" / "koi advance nahi" sets `advance_due = 0` (not missing).
- **I4:** if a spoken baseline differs from the stored previous total, trust the stored one and emit `BASELINE_MISMATCH`.
- **I5:** `advance_due` > `current_total` emits `ADVANCE_EXCEEDS_TOTAL`.

---

## 5. Deterministic parser specification

Entry point: `parse_utterance(text, today, active_state, known_clients) -> ParseResult` where `ParseResult = {intent, slots, patch_ops, item_ops, warnings, trace}`. `trace` is a list of short strings, one per fired rule (for example `"amount 18500 -> total (kw: total)"`), and is returned to the client for an explainability panel. All functions are pure and unit-tested.

### 5.1 `normalize.py`
1. Unicode NFC, lowercase, collapse whitespace, replace `—`, `–`, `:`, `;` with `,`. Right behind `client`, `name` and `naam` they become a space (`client: Anil`).
2. **Devanagari support (mandatory):** Web Speech `hi-IN` returns Devanagari. Convert Devanagari digits `०-९` to ASCII. Maintain a lexicon dict mapping common Devanagari tokens to their Roman canonical form: `नहीं→nahi`, `कल→kal`, `शाम→sham`, `सुबह→subah`, `परसों→parso`, `हज़ार/हजार→hazar`, `लाख→lakh`, `रुपये/रुपए→rupaye`, `सवा→sawa`, `डेढ़/डेढ→dedh`, `ढाई→dhai`, `साढ़े→sadhe`, `पौने→paune`, `टोटल→total`, `एडवांस→advance`, `और→aur`, `भी→bhi`, `हटा दो→hata do`, `कर दो→kar do`, `अगले→agle`, `सोमवार→somwar` (and the other weekdays), plus Devanagari spellings of all number words 1 to 100 and the item words in `lexicon.py`. Spelling variants are one word: with or without a dot (`हज़ार/हजार`), `ँ` or `ं`, and a nasal in front of a consonant (`पम्प/पंप`). For tokens not in the table, leave them as-is (they simply will not match). Document this limit in the README.
3. Strip fillers: `ji`, `jee`, `bhaiya`, `bhai`, `sahab`, `saab`, `sir`, `madam`, `uh`, `um`, `acha`, `theek hai`, `matlab` (kept as a correction marker, see 5.6). Honorifics are stripped **after** client extraction, which keeps them for display (`"Ramesh ji"`).
4. Tokenizer returns tokens with character offsets, so numbers and dates can be located by position.

### 5.2 `numbers.py` — Hindi/English numbers and INR amounts

Provide `NUM_WORDS` mapping every value 0 to 99 with at least two Roman spellings (for example `15: pandrah, pandra, fifteen`; `19: unnis, unees, nineteen`; `25: pachis, pacchis`; `75: pachattar, pachhattar`; `99: ninyanve, ninaanve`). Also scales: `sau/hundred=100`, `hazar/hazaar/hajar/hajaar/thousand/k=1000`, `lakh/lac/lakhs/lacs=1e5`, `crore/karod=1e7`.

**Fraction words:** `dedh=1.5`, `dhai/dhaai/adhai=2.5` (both bind to the next scale), `sawa=1.25`, `sadhe N=N+0.5`, `paune N=N-0.25`, each multiplied by the following scale.

Examples that must pass (these are in `test_numbers.py`):

| Input | Value |
|---|---|
| `pandra hazar` | 15000 |
| `paanch hazar paanch sau` | 5500 |
| `dedh hazar` | 1500 |
| `dhai sau` | 250 |
| `sawa lakh` | 125000 |
| `sadhe teen hazar` | 3500 |
| `paune do lakh` | 175000 |
| `ek lakh pachas hazar` | 150000 |
| `15,000` / `₹15000` / `Rs. 15,000/-` | 15000 |
| `1,50,000` | 150000 |
| `18k` | 18000 |
| `1.5 lakh` | 150000 |
| `bees rupaye` | 20 |
| `do hazar` | 2000 |

Algorithm: left-to-right accumulator over tokens. Maintain `total` and `current`. A number word adds to `current`. `sau` multiplies `current` by 100. Larger scales (`hazar`, `lakh`, `crore`) fold `current × scale` into `total`. A fraction word sets a pending multiplier applied to the next scale. Digit tokens are parsed after stripping commas (Indian or Western grouping). Stop on any non-numeric token.

**Money vs quantity:** a bare integer below 100 with no currency marker, no scale word and no slot keyword within 3 tokens is a **quantity** (`3 fan`), not money. A number is money if it has `₹/rs/rupaye`, a scale word, a comma-grouped value, 3 or more digits, or a slot keyword within ±3 tokens.

**Largest amount:** 99,99,99,999. A larger number is left out with the warning `AMOUNT_TOO_LARGE`.

### 5.3 `dates.py` — relative Indian dates

`today` is a timezone-aware `datetime` in a **fixed `+05:30` offset** (`timezone(timedelta(hours=5, minutes=30))`). Do not depend on `zoneinfo`/tzdata. The API accepts an optional `today` ISO string from the client or tests, and otherwise uses the current IST time.

Day words: `aaj=0`, `kal=+1` (always future in commitment context), `parso=+2`, `narso=+3`. Weekdays: `somwar/somvar/monday`, `mangalwar/mangal/tuesday`, `budhwar/budh/wednesday`, `guruwar/brihaspatiwar/veerwar/thursday`, `shukrawar/shukravar/friday`, `shaniwar/shanivar/saturday`, `raviwar/itwar/ravivar/sunday`.

- `agle <weekday>` / `next <weekday>`: the next such weekday **strictly after today**. `is <weekday>` / bare weekday: on or after today.
- `agle hafte` = +7 days. `N din mein`, `N din baad` = +N. `N hafte mein` = +7N. `mahine ke end tak` = last day of the month. `<D> tareekh` or `<D> <month name>`: the next occurrence of that date. Month names Roman and English, three-letter forms accepted.
- Time of day: `subah=09:00`, `dopahar=13:00`, `sham/shaam=18:00`, `raat=21:00`. Default time when none given: `18:00`.
- Output `{iso, display, phrase}`. Display format: `"Sat, 28 Nov 2026, shaam"` (the time-of-day word is appended only if one was spoken). Days with no time-of-day word display as `"Mon, 30 Nov 2026"`.

Must pass, with `today = Fri 2026-11-27`: `kal sham → 2026-11-28 18:00`; `parso → 2026-11-29`; `agle somwar → 2026-11-30`; `is somwar → 2026-11-30`; `agle hafte → 2026-12-04`; `5 december → 2026-12-05`; `3 din mein → 2026-11-30`.

### 5.4 `phonetic.py` — Indic Soundex and fuzzy matching

Implement `indic_key(word) -> str` as an Indic-aware phonetic key, applied to Roman text after lowercasing. Devanagari is first spelled the way it sounds (`राजकुमार→rajkumar`), so a spoken name matches a typed one:
1. Collapse repeated letters (`rameshh→ramesh`, `guptaa→gupta`).
2. Normalise aspirates and digraphs: `bh→b`, `dh→d`, `gh→g`, `kh→k`, `th→t`, `ph→p`, `chh→c`, `ch→c`, `sh/ś/ṣ→s`, `ck→k`, `q→k`, `z→j`, `w→v`, `y` between vowels kept as `y`.
3. Vowel classes: `ee/ii/i/y(final)→i`, `oo/uu/u→u`, `aa/a→a`, `ai/ae/e→e`, `au/ao/o→o`.
4. Drop `h` after a consonant, drop trailing `a` after 4 or more characters, and drop internal vowels except the first, so the key is consonant-skeleton + first vowel (like Soundex). Then map consonants to Soundex-style classes (`b,p,f,v→1`; `c,g,j,k,s,x→2`; `d,t→3`; `l→4`; `m,n→5`; `r→6`).
5. Return up to 6 characters.

Provide `damerau_levenshtein(a, b)` and `similarity(a, b) -> float` (0 to 1) combining 0.5 × exact-key match + 0.5 × (1 − normalised edit distance on the Roman strings after step 1 to 3). Expose `best_match(name, candidates, threshold=0.80)`. Two names score the average of their two least similar words, so two shared words can't hide a different first name.

Must-match pairs (in `test_phonetic.py`): `Ramesh / Rameshh / Ramesh jee`, `Sharma / Sarma / Sharmaa`, `Suresh / Sureshh`, `Mohd / Mohammad / Muhammad / Mohammed`, `Kumar / Kumaar`, `Singh / Sing`, `Venkat / Wenkat`, `Khan / Kaan`, `रमेश / Ramesh`, `राजकुमार / Rajkumar`, `अनिल कुमार शर्मा / Anil Kumar Sharma`. Must **not** match: `Ramesh / Rakesh`, `Suresh / Mahesh`, `Sharma / Verma`, `रमेश / सुरेश`, `Narendra Kumar Sharma / Harendra Kumar Sharma`.

Work items (`balcony wiring` ≈ `balkani wiring`) use the same per-token similarity, averaged over all of the longer item's tokens. Two Devanagari words are compared as spelled instead, apart from endings and long vowels (`कमरा / कमरों` match, `नल / नाली` don't). `ka kaam` at the end of both items is left out.

### 5.5 `lexicon.py`

Keyword tables, all lists of Roman + Devanagari-normalised forms:
- `TOTAL_KW`: total, kul, kul milake, sab milake, poora, final, fixed, rate, "mein ho jayega", `hoga`.
- `ADVANCE_KW`: advance, peshgi, token, booking, `pehle dena`, `adv`.
- `BASELINE_KW`: `pehle ... bola tha/kaha tha/tha/thi/baat hui thi`, `earlier`, `before it was`.
- `ADD_KW`: add, jodna, jodo, badhana, `bhi`, `aur ... karna/lagana/karwana`, `extra`, `naya`, `also`.
- `REMOVE_KW`: `hata do`, `hatao`, `nikal do`, `nikalo`, `cancel`, `nahi chahiye`, `mat karo`, `remove`, `drop`, `chhod do`.
- `CORRECTION_KW`: nahi, nahin, nai, galat, ruko, wait, sorry, `matlab`, `i mean`, actually, `nahi nahi`.
- `REVISION_KW`: `par ab`, `lekin ab`, `ab`, `ab total`, `badal ke`, `change karke`, `ab se`.
- `UNDO_KW`: undo, `wapas`, `pichla`, `last change`, `pehle jaisa`, `cancel last`. `REDO_KW`: redo, `phir se lagao`.
- `DISCOUNT_KW` (minus): kam, ghata, discount, off, chhoot, `kam kar do`. `EXTRA_KW` (plus): badha, extra, upar se, `aur de dunga`.
- Name prefixes/suffixes: `ji, jee, bhai, bhaiya, sahab, saab, sir, madam, mam`. Name context patterns: `<Name> (ji)? (ke|ki|ka) (ghar|dukaan|shop|office|kaam|event|shaadi|yahan)`, `<Name> (ji)? (ke|ki|ka) <work> ka kaam`, `client <Name>`, `<Name> (ji)? se baat`, `naam <Name> hai`. `<Name>` has up to three words, each with a capital letter or in Devanagari, and `bhai` can stand inside it (`Ramesh Bhai Patel`). Words from `NAME_BLOCKLIST` and `ORDINARY_WORDS` are no part of a name. Behind `client` and `naam` that also goes for `ABOUT_CLIENT` (`client khush hai`), unless a capital letter shows a name (`client Happy hai`). `client name <Name>` works like `naam <Name>`. The surnames in `NAMES_LIKE_NUMBERS` (`das`, `panda`, `sattar`, `bais`, `satra`, `chauvan`) are number words too. They stay numbers in amounts (`das hazar`), behind `ADDRESS_WORDS` (`flat number das ke ghar`), in Devanagari (`दस`), in `client das fan chahiye` (`client Das painting` is a name) and in a lone `das ji`, which can mean "ten, sir".
- `JOB_WORDS`: what the work is in front of `ka kaam` (`छत का काम`), so no name. Words that end like `तोड़ने`, `कपड़ों` and `वेल्डिंग` count too, except `NAMES_LIKE_JOBS`. `NO_JOBS` are neither work nor a name there (`मकान का काम`, `दो घंटे का काम`). `TRADES` are work alone and part of a name behind one (`राजू पेंटर का काम`). `BELONGINGS` can be a client (`होटल का काम`), but not behind a name (`रमेश के होटल का काम`). In `<Name> ki <work> ka kaam` a `TRADE_NOUN` as the work needs an honorific behind the name, because `रमेश की पेंटिंग का काम` looks like `फैक्ट्री की पेंटिंग का काम`.
- `ITEM_GLOSS`: at least 30 entries mapping Hinglish item words to `{en, hi}` for bilingual receipts, for example `wiring → {Wiring, वायरिंग}`, `fan → {Fan, पंखा}`, `tile → {Tile work, टाइल का काम}`, `plumbing → {Plumbing, प्लंबिंग}`, `paint → {Painting, पेंटिंग}`, `silai → {Stitching, सिलाई}`, `catering → {Catering, खानपान}`, `decoration → {Decoration, सजावट}`, `balcony → {Balcony, बालकनी}`, `logo → {Logo design, लोगो डिज़ाइन}`, `website → {Website, वेबसाइट}`. Unknown items are printed as spoken.
- `TRADE_NOUNS`: the item-head words used by item extraction (wiring, fitting, installation, repair, painting, polish, silai, stitching, catering, decoration, design, shoot, editing, fan, light, switch, tile, plumbing, pipe, cement, plaster, ...).

### 5.6 Slot extraction pipeline (`parser.py`)

Run the steps in this order. Each step appends to `trace`.
1. Normalise (5.1). Detect an **undo/redo** early exit.
2. **Client name:** apply the name-context patterns. Keep the surface form with honorific (`"Ramesh ji"`) for display, and use the stripped form for matching. If the active deal has a client and none is spoken, use the active deal's. Of known clients that sound the same, take the active deal's, then the one spelled the same way.
3. **Amount extraction** (5.2). For each money span, assign a **slot** by scanning ±3 tokens:
   - `TOTAL_KW` → `current_total`.
   - `ADVANCE_KW` → `advance_due`.
   - A span followed within 2 tokens by `bola tha/kaha tha/tha/thi`, or preceded by `pehle`, is **not** an advance. It is `previous_total` (the `pehle` ambiguity rule: "advance" means the keyword `advance`, never the word `pehle` alone).
   - `extra/aur/upar se/zyada` or adjacent to an item phrase via `ka/ke/ki/mein` → that item's `delta`/amount.
   - Unassigned money with no other candidate and a `kar do/rakho` setter → `current_total`.
4. **Self-correction inside one utterance.** If a `CORRECTION_KW` token sits between two spans for the same slot, or `REVISION_KW` splits the utterance, the **last** value wins for that slot. Example: `"total 15,000... nahi 16,000"` → 16,000. `"pehle 15,000 bola tha par ab ... total 18,500"` is **not** a correction: the span before `par ab` flagged with a baseline marker is `previous_total`, and the one after is `current_total`. A price keeps its item: `"wiring 5000, sorry 6000"` → wiring 6,000.
5. **Dates** (5.3). Classify each date span by nearest keyword within ±4 tokens: `ADVANCE_KW` → `advance_due_by`; `deadline/tak/khatam/complete/deliver/dena/ready` with a work verb or noun → `deadline`; a lone date with no advance keyword → `deadline`.
6. **Items.** Split the remaining text on `aur`, `and`, `,`, `+`, `plus`, `saath mein`, `bhi`. Keep chunks containing a `TRADE_NOUN` or, without one, a `JOB_WORDS` word in front of `ka kaam` (`छत का काम`). Strip amounts, dates, client phrases and trigger words. Convert a leading number word to a digit (`teen fan fitting → "3 fan fitting"`) and title-case the first letter. A chunk with an `ADD_KW` trigger becomes an `added` op. A chunk with `REMOVE_KW` becomes a `removed` op. In `new_deal`, all chunks are items.
7. Compute warnings (I1 to I5 are checked later in `transitions.py`).

### 5.7 Intent detection (`detect_intent`)

Evaluate in this exact order, first match wins:
1. `UNDO_KW` at the start of the utterance or alone → `undo`. `REDO_KW` → `redo`.
2. No active deal → `new_deal`.
3. A client name is present and `best_match(...)` against all known clients scores below 0.80 → `new_deal`. The text is then read as if no deal was active. Two exceptions: `client <X>` or `naam <X> hai` on its own corrects the name (`set_client` in 5.8), and an active deal without a client takes the name.
4. The utterance contains item ops (add/remove triggers or new `TRADE_NOUN` chunks) → `scope_change`.
5. Otherwise, if it matches the patch grammar (5.8) → `patch`.
6. Otherwise → `no_change`.

Note: `"nahi"` alone does not decide the intent. It only makes the parser prefer `patch` when step 4 and step 5 both match a total/advance/deadline setter.

### 5.8 Patch grammar (T3)

Each row produces a `patch_op`. Numbers use 5.2, dates use 5.3.

| Spoken form (examples) | Op |
|---|---|
| `total N kar do`, `N hi rakho`, `N mein final karo`, `nahi, total N` | `set_total(N)` |
| `N kam kar do`, `N ghata do`, `N ka discount`, `N off` | `adjust_total(-N)` |
| `N badha do`, `N aur extra`, `upar se N` (no item phrase) | `adjust_total(+N)` |
| `advance N kar do`, `advance N rakho` | `set_advance(N)` |
| `advance nahi`, `koi advance nahi`, `advance hata do` | `set_advance(0)` |
| `advance <date> tak` | `set_advance_by(date)` |
| `deadline <date>`, `<date> tak kar do`, `kaam <date> tak` | `set_deadline(date)` |
| `naam <X> hai`, `client <X>` on its own; `nahi, client <X> hai` also with a total or a date | `set_client(X)` |
| `<item> hata do`, `<item> nikal do`, `<item> nahi chahiye` | `remove_item(item)` (phonetic match, threshold 0.80; below it emit `ITEM_NOT_FOUND`) |
| `<item> ka N kar do` | `set_item_amount(item, N)`, then total is recomputed by I1 |

### 5.9 Optional LLM enhancer (`llm.py`)

- Active only if `os.environ.get("GEMINI_API_KEY")` is non-empty. Call the Gemini REST API (`generateContent`) via `urllib.request` with a **4-second timeout**, using `response_mime_type="application/json"` and a response schema equal to section 3.1. The model name comes from `GEMINI_MODEL`. Verify the default model name against Google's current docs when building, and note it in the README.
- The deterministic parser **always runs first**. The LLM result is only a candidate.
- **Validator guard:** accept the LLM output only if (a) it passes the Pydantic schema, (b) every rupee value in it can be traced to a number the deterministic extractor found in the transcript (or to a sum/difference of two of them), and (c) it does not contradict an amount the deterministic parser assigned with a strong keyword. Otherwise discard it silently and use the deterministic result. Any exception or timeout falls back to deterministic, with `parser_mode` unchanged.
- The LLM may only **fill slots the deterministic parser left empty** (for example an item name or a client name it could not extract). It never overrides amounts.
- `parser_mode` in responses is `"offline_deterministic"` or `"llm_assisted"`.

---

## 6. API contracts (all JSON, under `/api`)

### `GET /api/health`
```json
{ "status": "ok", "mode": "offline_deterministic",
  "mode_label": "Running in Offline Deterministic Mode (Optional LLM key not set)" }
```
With a key set: `"mode": "llm_assisted"`, `"mode_label": "LLM-Assisted Mode (Gemini) · deterministic validator on"`.

### `GET /api/demo`
Returns the three presets (`id`, `label_hi`, `label_en`, `transcript`), identical to section 8.

### `POST /api/parse-commitment`
Request:
```json
{ "transcript": "string (required, 1..2000 chars)",
  "deal_id": "string | null",
  "today": "ISO datetime | null",
  "client_phone": "string | null (10 digits, optional)" }
```
Response (200):
```json
{
  "deal_id": "d_x7k2pq",
  "version": 2,
  "revision": 0,
  "intent": "scope_change",
  "parser_mode": "offline_deterministic",
  "state": { "...seven fields from 3.1..." },
  "aux": { "...from 3.2..." },
  "baseline": { "...state of version-1, or null..." },
  "changes": [
    { "field": "current_total", "old": 15000, "new": 18500 },
    { "field": "advance_due_by", "old": "Sun, 29 Nov 2026", "new": "Sat, 28 Nov 2026, shaam" }
  ],
  "warnings": [ { "code": "BASELINE_MISMATCH", "message_hi": "...", "message_en": "..." } ],
  "trace": ["client: 'ramesh ji' matched d_x7k2pq (0.94)", "amount 15000 -> previous_total (baseline marker)"],
  "readback": { "lang": "hi-IN", "tts_text": "रमेश जी ...", "display_text": "Ramesh ji, kaam: ..." },
  "export": { "receipt_text": "...", "wa_url": "https://wa.me/?text=...", "ref": "PB-8F3A21C4" },
  "history": [ { "version": 1, "revision": 0, "intent": "new_deal", "transcript": "...", "ref": "PB-...", "undone": false } ],
  "can_undo": true, "can_redo": false
}
```
`changes` lists scalar fields that differ from the baseline (`current_total`, `advance_due`, `advance_due_by`, `deadline`, `client_name`). Item-level changes live in `state.work_items[].status`.

Errors: `422` with `{ "error": { "code": "EMPTY_TRANSCRIPT", "message_hi": "...", "message_en": "..." } }`. `TOO_MANY_ITEMS` means that the text names more than 50 items, that the deal would get more than 50, or that items in the text × items in the deal is over 1,000. Unknown `deal_id` returns 404 with the same shape. Language-level failures never raise; see T5.

### Other routes
- `GET /api/deals` returns `[{deal_id, client_name, version, updated_at, current_total}]`, newest first.
- `GET /api/deals/{deal_id}` returns the same envelope as parse (current state).
- `POST /api/deals/{deal_id}/undo` and `/redo` return the envelope (T4).
- `GET /api/deals/{deal_id}/export?phone=` returns `{receipt_text, wa_url, ref}`.
- `GET /api/deals/{deal_id}/readback` returns `{lang, tts_text, display_text}`.

### Rendering rules (`render.py`)
- **Hindi number words:** implement `to_hindi_words(n)` for 0 and up (hazaar, lakh, crore; 100 crore is "एक सौ करोड़") in **Devanagari** with a full 0 to 99 Devanagari table. `18500 → "अठारह हज़ार पाँच सौ"`. Provide the Roman equivalent for `display_text`.
- **Readback** (about 10 seconds, at most ~35 Hindi words): `"<client>, kaam: <items joined with 'aur'>. Kul <total words> rupaye. Advance <advance words> rupaye, <advance date phrase>. Deadline <date or 'abhi tay nahi hai'>. Kya yeh sahi hai?"`. Drop removed items from the spoken list (mention them as "<item> hata diya gaya"). `tts_text` is Devanagari for `hi-IN` voices. `display_text` is Roman.
- **WhatsApp receipt** (`receipt_text`), bilingual, using WhatsApp markup (`*bold*`, `~strike~`):
```
✅ *PakkaBol — Pakka Deal* (V2)
👤 Ramesh ji
━━━━━━━━━━
Kaam / काम:
• Poore ghar ki wiring / पूरे घर की वायरिंग — wahi / unchanged
• Balcony ki wiring / बालकनी की वायरिंग — ➕ ₹3,500 (naya / new)
Kul / कुल: ~₹15,000~ → *₹18,500*
Advance / अग्रिम: ₹5,000 — Sat, 28 Nov 2026, shaam tak
Deadline / समय सीमा: ⚠ tay nahi hua / not set
━━━━━━━━━━
Sahi ho to "Haan, pakka" likhein. / Reply "Yes, confirmed".
Ref: PB-8F3A21C4
```
Removed items render as `~Item~ — ✖ hata diya / removed`. Rupee amounts use Indian grouping (`1,18,500`). `wa_url = "https://wa.me/" + ("91"+phone if valid 10-digit else "") + "?text=" + urllib.parse.quote(receipt_text, safe="")`.

---

## 7. Frontend UI/UX (single screen, mobile-first, 360 to 430px design width)

Light, high-contrast theme for sunlight readability: page `#F4F1EA`, cards `#FFFFFF`, text `#111`, green `#0A7D32` on `#E3F6E8`, red `#B3261E` on `#FDE7E5`, amber `#8A5A00` on `#FFF1CC`, primary `#0B3D91`. System font stack (`system-ui, "Noto Sans Devanagari", sans-serif`), base 17px, tap targets ≥ 48px. Every dynamic region has `aria-live="polite"`. No external assets.

Layout, top to bottom, in one scrollable column:

1. **Header.** "PakkaBol · पक्का बोल" plus the **status pill** from `/api/health` (green dot, the exact `mode_label`). A "History" icon button opens a bottom sheet (7).
2. **Demo chips.** Three horizontally scrollable one-tap buttons: `① Pehla Quote`, `② Kaam Badha`, `③ Rate Sudhaar`. Tapping one fills the textbox and submits instantly. A small label above them reads "Mic nahi? Yahan tap karein."
3. **Dictation box.** `<textarea id="dictation" autofocus rows="3" lang="hi-IN" autocapitalize="off" autocorrect="off" spellcheck="false" inputmode="text">`, placeholder `Bolo ya likho: "Ramesh ji ke ghar ka kaam…"`. It must keep focus on load and after every submit so OS dictation / Wispr Flow works immediately. `Enter` (without Shift) submits, `Shift+Enter` adds a newline. A secondary "Parse karein" button sits under it. Each submit sends `deal_id` of the active deal.
4. **Commitment card** (empty state: a dashed outline reading "Pehla deal bolo"). Header: client name + version pills `V1 → V2` (and revision count if >0). Body:
   - Item rows with badges: `➕ Naya` (green background), `✖ Hata` (red, item text struck through), `= Wahi` (grey, muted). Added rows show `+₹3,500`.
   - **Total row:** previous total struck through in red, an arrow, and the current total in large bold ₹ (Indian grouping). If equal or no previous, show only the current total.
   - **Advance row:** `₹5,000` with its due date. When `changes` includes `advance_due_by`, show the old date struck through in red and the new one in green.
   - **Deadline row.**
   - **Amber chips** for every `missing_fields` entry, labelled in Hinglish (`Deadline batao`, `Advance batao`, `Total batao`, `Client ka naam`, `Kaam ki list`). Tapping a chip puts a hint in the box (`"deadline agle somwar"`), focuses it and starts the mic.
   - Warnings appear as amber banners in Hindi + English.
   - A collapsed "Kaise samjha?" disclosure that lists `trace`.
5. **Action row** (sticky above the mic): `↩ Undo` (disabled if `!can_undo`), **`🔊 Sun kar Pakka Karein`** (primary), **`💬 WhatsApp par Bhejein`** (green). After readback finishes, the first button shows a ✓ and the WhatsApp button gets a short pulse. WhatsApp is never blocked, but if the user taps it before listening, show a toast "Pehle sun lein?" with a "Phir bhi bhejein" action.
6. **Receipt preview** (collapsed `<details>`): the `receipt_text` in a monospace block, a `Copy text` button, a `Copy / save as image` button that renders the receipt to a `<canvas>` (system fonts, white card, green/red styling, ref code at the bottom), then `navigator.clipboard.write` with a PNG blob, falling back to a download link. An optional collapsible "Client ka WhatsApp number (optional)" field adds the phone to `wa_url`.
7. **History bottom sheet.** Lists versions/revisions with transcript snippets, timestamps and ref codes. Tapping one shows that state read-only (baseline view). Also lists other deals from `GET /api/deals`, tap to switch the active deal.
8. **Persistent mic button.** A 72px circular FAB, bottom-centre, fixed, always visible, above the keyboard on mobile (use `env(safe-area-inset-bottom)` and `position: fixed`). States: idle (blue), listening (red with pulse + live interim text streamed into the textarea), unsupported (grey, toast: "Is browser mein mic nahi hai — keyboard ka mic ya Wispr Flow use karein"). On a final transcript it fills the textbox and auto-submits. A small `hi-IN / en-IN` toggle chip sits next to the mic.

**`speech.js`:** `SpeechRecognition || webkitSpeechRecognition`, `continuous=false`, `interimResults=true`, default `lang='hi-IN'`. Handle `not-allowed`, `no-speech`, `network` errors with a Hinglish toast. Note in the README that the mic needs a secure context (`localhost` qualifies) and that Chrome's recognizer uses Google's servers, so offline, the mic falls back to OS dictation or typed text. There is no cloud STT dependency: the typed box and demo chips guarantee the flow works with zero network. TTS: `speechSynthesis.speak()` with `lang='hi-IN'`, rate 0.95, choosing a voice whose `lang` starts with `hi` (fall back to `en-IN`, then the default). Wait for `voiceschanged`. If no voice is found, show the `display_text` and a toast. Provide a "Stop" toggle on the same button while speaking.

**Persistence and PWA.** The backend is the source of truth for history. The frontend stores `active_deal_id` and the last response in `localStorage` (try/catch) so the card re-renders instantly on reload before the network call returns. `manifest.webmanifest`: `name "PakkaBol"`, `short_name "PakkaBol"`, `start_url "/"`, `display "standalone"`, `background_color "#F4F1EA"`, `theme_color "#0B3D91"`, the SVG icon (`purpose "any maskable"`). `sw.js`: cache-first for the app shell (`/`, CSS, JS, manifest, icon), network-first for `/api/*` with no API caching. Register it on load. Bump a `CACHE_VERSION` constant on changes.

---

## 8. Demo mode (3 presets, a coherent single story)

Treat today as **Fri 27 Nov 2026** when verifying. Presets run in order against the same deal.

1. **Initial quote**
   `Ramesh ji ke ghar ka kaam — poore ghar ki wiring aur teen fan fitting, total pandra hazar, advance paanch hazar parso tak.`
   Expected V1: client `Ramesh ji`; items `Poore ghar ki wiring` and `3 fan fitting` (both `added`, delta 0); `previous_total null`; `current_total 15000`; `advance_due 5000`; `advance_due_by` Sun, 29 Nov 2026; `deadline ""`; `missing_fields ["deadline"]` (amber).
2. **Mid-job scope addition**
   `Ramesh ji ke ghar ka kaam — pehle 15,000 bola tha par ab balcony ki wiring bhi add karni hai, total 18,500 hoga, aur advance 5,000 kal sham tak.`
   Expected V2: same client (phonetic match); earlier items `unchanged`; `Balcony ki wiring` `added` with `delta_amount 3500` (derived); `previous_total 15000`; `current_total 18500`; `advance_due 5000`; `advance_due_by` changes to Sat, 28 Nov 2026, shaam (old date shown struck through); `deadline` still missing (amber stays).
3. **Voice price correction**
   `Nahi, total 18,000 kar do.`
   Expected: `patch`, version 2, revision 1; `current_total 18000`; `Balcony ki wiring` delta recomputed to `3000`; the card shows `~₹15,000~ → ₹18,000`; everything else untouched.

---

## 9. Tests (pytest, run offline)

- `test_numbers.py`: every row of the table in 5.2, plus quantity-vs-money cases (`3 fan` is quantity, `3 hazar` is money) and Devanagari input (`पंद्रह हज़ार → 15000`, `१८,५०० → 18500`).
- `test_dates.py`: every example in 5.3 with `today = 2026-11-27T10:00+05:30`.
- `test_phonetic.py`: match and non-match pairs in 5.4.
- `test_parser.py`: the three demo transcripts at the slot level; self-correction (`total 15,000 nahi 16,000 → 16000`); `advance nahi → 0`; `discount` and `kam kar do`; item removal (`balcony wala hata do`); intent detection order, including `undo`.
- `test_flow.py`: using `TestClient` and a temp `DB_PATH`, replay the three presets in order and assert the exact fields from section 8. Then `undo` goes V2/r1 → V2/r0, `undo` again goes back to V1, `redo` goes forward. Assert `/api/deals/{id}/export` returns a `wa_url` that starts with `https://wa.me/?text=` and decodes to a receipt containing `₹18,000`. Assert that the hash chain verifies (recompute each hash from its predecessor).
- Also assert that with `GEMINI_API_KEY` unset, `/api/health` returns the exact offline `mode_label`, and that no test requires network.

---

## 10. Build order

1. `models.py`, `numbers.py`, `dates.py`, `phonetic.py` with their tests green.
2. `lexicon.py`, `normalize.py`, `parser.py` with `test_parser.py` green.
3. `store.py`, `transitions.py`, `render.py`, `engine.py`, `main.py` with `test_flow.py` green.
4. Frontend files; serve and check it in a browser at 390px width.
5. `llm.py` (guarded), the Dockerfile, compose, `.env.example`, `README.md` (what it is, one-command run, architecture diagram in ASCII, demo script, limits such as Devanagari coverage and mic network needs, "Decisions" section).
6. Run the verification checklist below and fix anything that fails.

---

## 11. Verification checklist (all must pass before you finish)

Run these from a fresh clone with **no `.env` and no environment variables set**:

- [ ] `docker compose up --build` completes with no errors and no prompts, and the container reports healthy.
- [ ] `curl localhost:3000/api/health` returns `"mode":"offline_deterministic"` and the exact label `Running in Offline Deterministic Mode (Optional LLM key not set)`.
- [ ] `http://localhost:3000` loads the UI. The status pill shows the offline text, the textarea is focused, the mic FAB is visible, and the three demo chips are present.
- [ ] `docker compose exec pakkabol pytest -q` passes fully.
- [ ] Tapping chips ①, ②, ③ in order produces exactly the states in section 8 (verify through the UI and with `curl` on `/api/parse-commitment`). Chip ② shows green `➕ Balcony ki wiring +₹3,500`, struck-through red `₹15,000 → ₹18,500`, the amber deadline chip, and the revised advance date. Chip ③ shows `₹18,000` with the balcony delta now `+₹3,000`.
- [ ] Typing `Undo last change` reverts chip ③. Typing `undo` again reverts to V1. Nothing resets fields it should not.
- [ ] `🔊 Sun kar Pakka Karein` speaks (or, with no Hindi voice, displays the readback text with a toast). The text is ≤ ~35 words and contains the Hindi number words.
- [ ] `💬 WhatsApp par Bhejein` opens a URL beginning `https://wa.me/?text=`, whose decoded text matches the bilingual receipt, including the `PB-XXXXXXXX` ref.
- [ ] `Copy as image` produces a PNG (or a download fallback).
- [ ] Disconnect the network (or run with `--network none` for the tests): the app shell still loads from the service worker, and typed/demo input still works. Browser DevTools shows no failed external requests. `grep -rE "https?://" frontend/` returns only `wa.me` and standard XML namespace strings.
- [ ] Chrome Lighthouse (mobile) reports the PWA as installable.
- [ ] `docker compose down && docker compose up` keeps deal history (volume persisted). `docker compose down -v` resets it.
- [ ] Setting `GEMINI_API_KEY=invalid` and restarting still works: the pill switches to LLM mode, any failed call silently falls back to deterministic, and nothing crashes.
- [ ] Parser package has ≥ 400 lines of logic; `README.md` documents the run command, the decisions, and the known limits.

Definition of done: every box above is ticked, and the repo contains no secrets.
