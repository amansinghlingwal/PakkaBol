# PakkaBol · पक्का बोल

**Bolo, aur deal pakki.** PakkaBol is a voice-first micro-agreement and scope tracker for Indian
electricians, contractors, tailors, event vendors and freelancers who negotiate in code-switched
Hinglish. You speak (or type, or dictate with Wispr Flow) the deal. PakkaBol turns it into a
commitment card that tracks scope changes from version to version. It reads the card back in Hindi
and sends a bilingual WhatsApp receipt with a tamper-evident reference number.

Built for the Scaler × Wispr Flow *India Runs on Voice* hackathon (Round 2: Livelihoods and small
business).

- **Works fully offline, with no API keys.** All parsing is deterministic Python in `backend/parser/`
  (about 2,000 lines): no ML, NLP packages or LLM calls on the default path.
- **Remembers what was agreed before.** V1 → V2 diffs show what was added (green), what was removed
  (red, struck through), the old and new totals, and a revised advance date.
- **Accepts spoken corrections.** "Nahi, total 18,000 kar do" patches the current version instead of
  creating a fake V3. Undo and redo are a linear history.
- **Tamper-evident.** Every event is SHA-256 hash-chained in SQLite, and the receipt ref is `PB-` plus
  the first 8 hex characters of that hash.

| Desktop | Phone |
|---|---|
| ![PakkaBol on desktop: the pitch beside the app](docs/app-desktop.png) | ![A deal card on a phone: V1 to V2, balcony +₹3,000, total ₹15,000 → ₹18,000](docs/app-phone.png) |

## Run it (one command)

```bash
docker compose up --build
```

Open <http://localhost:3000>. You don't need a `.env` file or any keys. The status pill reads
`Running in Offline Deterministic Mode (Optional LLM key not set)`.

- Health check: `curl localhost:3000/api/health`
- Tests inside the container: `docker compose exec pakkabol pytest -q`
- Data lives in the `pakkabol-data` volume. `docker compose down` keeps it, and
  `docker compose down -v` wipes it.
- Optional LLM: `GEMINI_API_KEY=... docker compose up --build`. See `.env.example`.

Without Docker (Python 3.11):

```bash
python -m venv .venv && . .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install -r backend/requirements.txt
pytest -q
DB_PATH=./pakkabol.db uvicorn backend.main:app --port 3000
```

## Architecture

```
  Browser (PWA, vanilla JS, no CDN)                         FastAPI (Python 3.11)
 ┌────────────────────────────────────┐   POST /api/parse-commitment   ┌──────────────────────────────┐
 │ textarea ◄── Web Speech (hi-IN)    │ ─────────────────────────────► │ main.py   routes, static /   │
 │      ◄── OS dictation / Wispr Flow │                                │   │                          │
 │ demo chips ① ② ③                   │                                │ engine.py  orchestrator      │
 │                                    │   envelope: state, aux,        │   │  1 parse   2 transition   │
 │ card.js     V1→V2 commitment card  │ ◄──────────────────────────────│   │  3 persist 4 render       │
 │ speech.js   hi-IN speechSynthesis  │   baseline, changes, warnings, │   ▼                          │
 │ receipt.js  canvas PNG, copy       │   trace, readback, export,     │ parser/  (deterministic)     │
 │ app.js      state, undo, history   │   history, can_undo/redo       │   normalize → numbers → dates│
 │ sw.js       cache-first shell      │                                │   → phonetic → lexicon       │
 │ localStorage: last response        │                                │   → parser (slots, intent)   │
 └───────────────┬────────────────────┘                                │   │      ▲ llm.py (optional, │
                 │ https://wa.me/?text=…                               │   │      │  guarded, fills   │
                 ▼                                                     │   ▼      │  empty slots only)│
            WhatsApp (bilingual receipt, Ref PB-XXXXXXXX)              │ transitions.py T1–T5, I1–I5  │
                                                                       │ render.py  Hindi words,      │
                                                                       │            readback, receipt │
                                                                       │ store.py   SQLite event log  │
                                                                       │            + SHA-256 chain   │
                                                                       └──────────────────────────────┘
```

Each utterance goes through these steps:

1. **Normalise.** Devanagari is mapped to Roman, and fillers are stripped.
2. **Undo/redo check.** Exits early if the utterance is an undo or redo command.
3. **Client name.** Found from patterns such as "X ji ke ghar" and phonetically matched against known
   clients, whether they are written in Hindi or in Roman letters.
4. **Dates, then amounts.** Each amount is assigned to a slot from keywords within ±3 tokens, and the
   last value wins on a self-correction.
5. **Items.** Split on aur, bhi and commas, then sorted into add and remove triggers.
6. **Intent.** Decided in the SPEC 5.7 order.
7. **Transition.** T1 new deal, T2 scope change, T3 patch, T4 undo/redo or T5 no change.
8. **Invariants.** I1 to I5 are checked.
9. **Persist and render.** The event is stored and the response envelope is built.

Every rule that fires adds a line to `trace`, which the UI shows under **"Kaise samjha?"**.

## 60-second demo script

Start from an empty card with today taken as Fri 27 Nov 2026. To pin the date, open
`http://localhost:3000/?today=2026-11-27T10:00:00%2B05:30`.

| Time | Do | Say / point at |
|---|---|---|
| 0:00 | Open the app | "Electrician Ramesh ji ka deal. Mic, keyboard dictation ya Wispr Flow, sab chalega. Aur bina internet ke." Point at the green offline pill. |
| 0:08 | Tap **① Pehla Quote** | V1: two items, ₹15,000, advance ₹5,000 by Sun 29 Nov. The amber **Deadline batao** chip shows what is still missing. |
| 0:18 | Tap **② Kaam Badha** | V1 → V2: green ➕ Balcony ki wiring **+₹3,500** (worked out from the totals), red struck-through ~₹15,000~ → **₹18,500**, and the advance date moves from Sun 29 Nov to Sat 28 Nov evening. |
| 0:30 | Tap **③ Rate Sudhaar** | "Nahi, total 18,000 kar do" patches V2 (sudhaar 1) instead of making a V3. Balcony becomes **+₹3,000**. |
| 0:38 | Tap **🔊 Sun kar Pakka Karein** | Hindi readback: "…कुल अठारह हज़ार रुपये… क्या यह सही है?" The button gets a ✓. |
| 0:46 | Tap **💬 WhatsApp par Bhejein** | Bilingual receipt with ~strike~ and *bold* markup and Ref `PB-XXXXXXXX`. |
| 0:52 | Type `undo`, press Enter | Goes back to V2 before the correction. Open **History** to see every version and its ref. |
| 0:58 | Open **Kaise samjha?** | Every parser decision, one line each. No black box. |

## Security

The repository holds no keys or secrets; `.env` is git-ignored and `.env.example` has placeholders
only. A public copy is protected against abuse that could cost money or leak data:

| Threat | Protection |
|---|---|
| Spamming requests to run up a Gemini bill (when a key is set) | At most 20 LLM calls per client IP per hour and 300 per server per day (`LLM_CALLS_PER_IP_PER_HOUR`, `LLM_CALLS_PER_DAY`); past that the app quietly stays deterministic. The LLM runs only for incomplete new deals, never on every request. |
| Flooding the server | Per-IP rate limits: 30 writes a minute and 1,000 a day, 120 reads a minute (429 with `Retry-After`). |
| Huge requests | Request bodies over 16 KB are refused with 413, including chunked uploads; transcripts are capped at 2,000 characters. |
| Texts written to keep the parser busy | A deal has at most 50 items. One text can name up to 20 for a full deal, more for a smaller one; past that the server answers 422. Only the first 100 characters of a name or an item are compared, 66 in Hindi letters. The slowest text tried takes 0.8 seconds, or 2.3 on a device with 2,000 saved clients. |
| Filling the disk | A cap on stored events (`MAX_EVENTS`, 200,000) and on deals per device (`MAX_DEALS_PER_DEVICE`, 2,000), returning 507. |
| Reading other people's deals | Each browser gets a random 128-bit device id (`X-Device-Id`). Every deal route checks ownership and answers 404 for any other device's deal; deal ids are format-checked. |
| Phone numbers in server logs | A client's number reaches the server only in a request body. Servers write every URL to their logs, so no route takes it from the URL. |
| Injection | SQL uses parameters only; the frontend never builds HTML from data (`textContent` only); a strict Content-Security-Policy allows scripts, styles and connections from this origin only. |
| Clickjacking and leaks | `X-Frame-Options: DENY`, `frame-ancestors 'none'`, `nosniff`, `Referrer-Policy: no-referrer`; no server banner; API docs (`/docs`, `/openapi.json`) are not served. |
| Container escape | Runs as an unprivileged user (uid 10001), with all Linux capabilities dropped, `no-new-privileges`, and memory and process limits. Dependencies are pinned to exact versions. |

Limits are in-memory and per container, which fits this single-container prototype. Behind a
reverse proxy, every request appears to come from the proxy's IP, so the per-IP limits would apply to
all visitors together. Run uvicorn with `--proxy-headers` and a trusted `--forwarded-allow-ips` there.
The prototype has no user accounts: the device id keeps visitors apart but is not a login, so
clearing the browser's storage starts a fresh, empty history.

## Known limits

- **Devanagari coverage is lexicon-based.** Number words 0 to 100, scale and fraction words, weekdays,
  slot keywords and about 60 common item words are mapped to Roman, in either spelling ("पेंटिंग" and
  "पेन्टिंग"). Almost 700 more job words are known in front of "का काम" ("छत का काम", roof work). Any
  other Devanagari word passes through unchanged and simply won't match a keyword; in front of "का काम"
  it is taken for a client. Client names spoken in Devanagari are kept as spoken ("रमेश जी") and
  compared by their sound, so "Ramesh ji" is the same client.
- **A client's name has at most three words.** "Anil Kumar Singh Sharma ji" is saved as "Kumar Singh
  Sharma ji". Typed without capital letters only the last word counts: "ramesh sharma ji" becomes
  "Sharma ji". A short form is another client: "Anil Sharma ji" doesn't find the deal of "Anil Kumar
  Sharma ji".
- **The mic needs a network in Chrome.** Chrome's `SpeechRecognition` sends audio to Google's servers,
  and the mic needs a secure context (`localhost` qualifies). Offline, use OS keyboard dictation, Wispr
  Flow, typing or the demo chips. These all go through the same textarea, so the full flow works with
  zero network. Hindi speech output depends on the device having a `hi-*` voice. Without one, the
  readback text is shown on screen with a toast.
- **The grammar is deterministic, not open-ended.** Clients are found only through context patterns
  ("X ji ke ghar", "client X", "naam X hai", "X se baat"). Item heads must be in `TRADE_NOUNS` or, in
  front of "ka kaam", in `JOB_WORDS`. Unusual phrasing gives `NOTHING_UNDERSTOOD` rather than a guess.
- **Two new items with no amounts can't be split.** The card shows one "Kul badlav +₹X" line
  (`DELTA_UNATTRIBUTED`).
- **Lighthouse installability is untested.** The manifest uses a single maskable SVG icon. Some older
  Android launchers want PNG icons.
- **The LLM path has only been tested with a mocked network.** The Gemini request is built per the
  current REST docs, but it was never run against the live API during development. Google also
  restricts 2.5-model access for some new accounts. Either way, a failure falls back silently.

## Decisions

The spec left these open, or this build interprets it as follows:

**Layout and runtime**
- **Repo root = `pakkabol/`.** The tree from SPEC section 1 sits directly at the repository root.
- **`DB_PATH` defaults to `/data/pakkabol.db`.** If that isn't writable, it falls back to
  `./pakkabol.db`, then to an in-memory database, with a logged warning. It never crashes on boot. The
  store opens lazily on the first request, so importing the app never creates a file. On Windows
  without Docker, set `DB_PATH` explicitly.
- **`today` override.** The API accepts `today` (ISO), and the UI forwards a `?today=` URL parameter
  so the demo can pin Fri 27 Nov 2026. Otherwise the current IST time is used, with a fixed +05:30
  offset and no tzdata.

**Parser**
- **Indic Soundex keeps the first letter**, like classic Soundex, instead of the first vowel. Keeping
  the vowel would make Mohammad and Muhammad differ (o vs u). A small abbreviation table
  (Mohd/Md → Mohammad, Sk → Shaikh) runs before keying, because no phonetic key can bridge "Mohd" to
  "Mohammad".
- **Context words override number words.** "do" after a verb ("kar do", "hata do") is not 2, and
  "saath mein" is not 60.
- **Capital letters are not evidence of a name.** Chrome's speech-to-text capitalises words at random
  ("Ghar Ki TV Sahi Kahana"), so a capital alone proves nothing. For weak context nouns ("ka kaam",
  "ka order", "ka function", "ki party", "ke yahan"), the word before must have an honorific or be in
  Devanagari. This stops "chhat ka kaam" (roof work) and "Ghay ka kaam" (a mishearing of "ghar")
  from becoming clients. Strong nouns (ghar, dukaan, shop, office, shaadi…) still work.
- **"छत का काम" is roof work, "रमेश का काम" is a client.** In Hindi letters the two look alike, so a
  list of job words decides, with the endings of "तोड़ने" (to break) and "वेल्डिंग" (welding). "रमेश की
  छत का काम" is roof work for Ramesh. "रमेश की पेंटिंग का काम" stays in the open deal, because
  "फैक्ट्री की पेंटिंग का काम" (painting the factory) looks the same. With "रमेश जी की" it is a client.
  "गुप्ता फर्नीचर का काम" counts as furniture work, although it can be a shop's name. "गुप्ता फर्नीचर
  की दुकान" (the shop) is a client.
- **Names and items in Devanagari are spelled out in Roman before they are compared.** "राजकुमार" is
  read as "rajkumar", without the "a" that nobody says. If two clients sound the same, the one whose
  deal is open wins, then the one spelled the same way. Two items that are both in Devanagari are
  compared as spelled, apart from their endings, because नल (tap) and नाली (drain) look alike in Roman.
- **Up to three Devanagari words before "जी के घर" are one name.** There are no capital letters to go
  by, so a list keeps out words like "हमारे" and "अरे". In Roman letters each word of a name needs a
  capital letter, and the list keeps out "Suno", which has one because it starts the sentence.
- **A title is kept only in front of a surname.** "Dr Sharma ji" is saved like that, "Dr Anil Sharma ji"
  as "Anil Sharma ji".
- **"Bhai" can be part of a name.** "Ramesh Bhai Patel ke ghar" is a client with three names, while
  "Ramesh bhai ke ghar" stays Ramesh with an honorific.
- **Two names are as similar as their two worst words.** Anil Kumar Sharma and Sunil Kumar Sharma have
  two of three words in common and are still two clients.
- **Not every word behind "client" is a name.** "client ne bola" and "client khush hai" are about the
  client of the open deal. A list keeps such words out, and "raha hai" or "kar diya" gives away a verb
  that is not in it. Any other word becomes a client, also in "client doctor hai". A name that is a
  word as well needs a capital letter: "client Happy hai" is a client, "client happy hai" is not.
- **"Das" is a surname and the number ten.** "Ramesh Das ji ke ghar" is a client, "das hazar" is an
  amount. Panda (15), Satra (17), Bais (22), Chauvan (54) and Sattar (70) work the same way. "client Das
  painting 7000" is about a client and "client das fan chahiye" about ten fans: there the capital
  letter decides. "das ji" in small letters changes nothing, because it can be the answer "ten, sir".
  In Hindi letters the two are spelled differently (दास and दस).
- **A name + honorific opening a clause is a client,** even without "ke ghar": "Ramesh Ji ghar ka
  kaam…". This applies only at the start of the utterance or right after a comma, so "kaam karna hai
  Ramesh ji" or "theek hai ji" don't invent clients. Behind two or three words only "ji" counts,
  because "maan jaiye sir" (please agree, sir) is no name.
- **Devices are items, and "sahi karna" means repair.** TV, laptop, mobile, fridge, cooler, washing
  machine, printer, CCTV, motor and similar words count as work items. A following
  "sahi / theek / repair / marammat" makes the item "<device> repair" (or "servicing"). This also
  works across "bhi" ("laptop bhi sahi karna") and in Devanagari ("टीवी सही करना").
- **Common speech-to-text mishearings are mapped.** "tote" and "totel" → total, "panda" and
  "pandara" → 15, "laiten" → lights.
- **A lone amount is not dropped.** One amount with no keyword goes to the only new item that has no
  price ("laptop sahi karna, 2000 rupaye"). With no item at all, it becomes the total. "15,000 mein"
  and "denge" also set the total.
- **A corrected price doesn't have to name its item again.** "wiring 5000, sorry 6000" makes the wiring
  ₹6,000. Discounts and extras work the same way.
- **The largest amount is ₹99,99,99,999.** Anything above is a phone number or a mishearing. It is left
  out, and the card says so.
- **Dates are found before amounts,** so "5 december" never turns into ₹5. Trace lines still follow
  the spec's step order.
- **Some date phrases need extra context.** A bare "3 din" is a duration. "3 din mein" or "3 din baad"
  is a date. Three-letter weekday forms (sat, sun, mon) count only after "agle" or "is", because "sat"
  is also 7.
- **Dates display without zero-padding:** "Sat, 5 Dec 2026".
- **"client X" renames the active deal only on its own** (`set_client`). "client Anil", "naam Anil
  hai" and "nahi, client Anil hai, total 18000" correct the name. "client Anil, wiring 5000" is work
  for somebody else, like "Anil ke ghar wiring 5000". With an active deal, naming a different known
  client switches to that deal, and naming a new one starts a deal that takes nothing from the open
  one. With no active deal, T1 always creates a new one.
- **A spoken previous total plus a new total, with no item,** is a scope change: T2's "new total
  with a scope word".
- **Removing an item is a scope change** (5.7 step 4 comes before patch). It is still listed in
  `patch_ops` as `remove_item`.
- **Partial references are matched by coverage.** "balcony wala hata do" averages the match over the
  query's tokens, so it finds "Balcony ki wiring" at the 0.80 threshold.
- **"nahi" prefers a patch.** An utterance starting with a correction word and containing a
  total/advance/deadline setter drops guessed (untriggered) items and patches instead.

**State and history**
- **`aux` has a fourth key, `item_amounts`.** It stores each item's last known amount so a later
  version can remove it with `delta = -amount` after it was carried over as `unchanged`. `state` still
  has exactly seven fields.
- **A new item with no price never erases the total.** The total stays at the previous total plus
  the known deltas. The item is marked as priced later, so the next spoken total gives it its delta
  (derived delta rule). Example: "Repair laptop" keeps ₹1,500; "kul 3,500" then shows the laptop at
  +₹2,000.
- **A sentence that isn't understood stays in the text box,** with a hint toast, so it can be fixed
  instead of spoken again.
- **The hash chain is per deal,** over all of the deal's events in insertion order. Redo restores the
  oldest undone event, which is the one undone most recently. Any new event deletes the undone tail.
- **History entries include each version's `state` and `aux`,** so the history sheet can show any
  version read-only without another request.
- **The `deals` table has one extra column, `owner`,** beyond SPEC 3.3. It holds the device id that
  scopes who can see a deal (see Security). Older databases are migrated on start; their deals stay in
  the anonymous scope.

**Receipt and readback**
- **`/export` takes the client's number by `POST`, in the body.** SPEC 6 has it in the URL
  (`/export?phone=`), which would write it to the server log. `GET` still returns the receipt
  without a number.
- **Readback dates use the calendar form** ("28 Nov shaam tak") rather than the phrase as spoken.
  "kal" is wrong a day later.
- **Readback has a 35-word budget** (about 10 seconds). It names at most 3 items. When it would run
  over, it first shortens "Deadline abhi tay nahi hai" to "Deadline tay nahi", then names fewer
  items ("aur N aur kaam"), and finally speaks only the item count. Very large amounts (crores) can
  still go over, because their number words alone are long.

**Frontend**
- **WhatsApp opens through a temporary `<a target="_blank" rel="noopener">`.**
  `window.open(…, "noopener")` always returns `null`, which can't be told apart from a blocked popup.
- **The service worker bypasses the HTTP cache on install** (`cache: "reload"`). Bump `CACHE_VERSION`
  in `frontend/sw.js` on every frontend change.

**Optional LLM (`backend/llm.py`)**
- **Active only when `GEMINI_API_KEY` is non-empty.** It calls
  `v1beta/models/{GEMINI_MODEL}:generateContent` via `urllib.request`, with a 4 s timeout,
  `responseMimeType: application/json` and `responseJsonSchema` set to the SPEC 3.1 state schema.
  Google's docs mark the older `responseSchema` field as deprecated.
- **The default model is `gemini-2.5-flash`.** As of Nov 2026, Google's docs list it as the stable
  2.5 Flash model.
- **It runs only for new deals (no active deal)** and only when the deterministic result is missing a
  client, items or a total. It fills empty slots and never overrides one.
- **Guard.** The candidate must have exactly the seven keys and pass Pydantic `extra="forbid"`. Every
  rupee value must be a number found in the transcript, or a sum or difference of two of them. Values
  already on the active deal also count. It must not contradict a keyword-assigned amount. Any
  failure, timeout or rejection is silent and is recorded only in `trace`. `parser_mode` reports the
  configured mode either way.

**Tests**
- **One pytest warning.** Starlette warns that `httpx` is deprecated for its test client in favour of
  `httpx2`. The spec fixes `httpx` as the dependency, so the warning is expected.
