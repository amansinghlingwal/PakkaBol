/* State, API calls, wiring. */
(function () {
  "use strict";

  var STORE_KEY = "pakkabol.v1";
  var FALLBACK_PRESETS = [
    { id: "pehla_quote", label_hi: "① Pehla Quote", transcript: "Ramesh ji ke ghar ka kaam — poore ghar ki wiring aur teen fan fitting, total pandra hazar, advance paanch hazar parso tak." },
    { id: "kaam_badha", label_hi: "② Kaam Badha", transcript: "Ramesh ji ke ghar ka kaam — pehle 15,000 bola tha par ab balcony ki wiring bhi add karni hai, total 18,500 hoga, aur advance 5,000 kal sham tak." },
    { id: "rate_sudhaar", label_hi: "③ Rate Sudhaar", transcript: "Nahi, total 18,000 kar do." }
  ];

  // English micro-subtitles shown under the Hinglish demo chips.
  var CHIP_SUBTITLES = { pehla_quote: "Initial", kaam_badha: "Add Scope", rate_sudhaar: "Revise" };
  var SPEAK_LABEL = "🔊 Sun kar Pakka Karein";
  var SPEAK_SUB = "Listen & confirm";

  var $ = function (id) { return document.getElementById(id); };
  var ui = {
    pill: $("status-pill"), pillText: $("status-text"), chips: $("demo-chips"),
    box: $("dictation"), parse: $("parse-btn"), newDeal: $("new-deal-btn"), card: $("card"),
    readback: $("readback-text"), receipt: $("receipt"), receiptText: $("receipt-text"),
    copyText: $("copy-text-btn"), copyImage: $("copy-image-btn"), download: $("image-download"),
    phone: $("client-phone"), undo: $("undo-btn"), speak: $("speak-btn"), wa: $("wa-btn"),
    mic: $("mic-btn"), lang: $("lang-btn"), historyBtn: $("history-btn"),
    sheet: $("history-sheet"), sheetBody: $("sheet-body"), sheetClose: $("sheet-close"),
    backdrop: $("sheet-backdrop"), toast: $("toast")
  };

  var app = {
    dealId: null,
    env: null,
    busy: false,
    heardReadback: false,
    lang: "hi-IN",
    todayOverride: new URLSearchParams(location.search).get("today")
  };

  // ---------------------------------------------------------------- storage
  function save() {
    try {
      localStorage.setItem(STORE_KEY, JSON.stringify({
        active_deal_id: app.dealId, last_response: app.env, lang: app.lang, phone: ui.phone.value
      }));
    } catch (e) { /* storage unavailable: the backend is the source of truth */ }
  }

  function load() {
    try {
      var raw = localStorage.getItem(STORE_KEY);
      return raw ? JSON.parse(raw) : null;
    } catch (e) { return null; }
  }

  // ---------------------------------------------------------------- toast
  var toastTimer = null;
  function toast(message, action) {
    clearTimeout(toastTimer);
    ui.toast.textContent = "";
    var span = document.createElement("span");
    span.textContent = message;
    ui.toast.appendChild(span);
    if (action) {
      var b = document.createElement("button");
      b.type = "button";
      b.textContent = action.label;
      b.addEventListener("click", function () { hideToast(); action.run(); });
      ui.toast.appendChild(b);
    }
    ui.toast.hidden = false;
    toastTimer = setTimeout(hideToast, action ? 6000 : 3500);
  }
  function hideToast() { ui.toast.hidden = true; }

  // ---------------------------------------------------------------- api
  // A random id for this browser. The server shows each device only its own deals.
  var DEVICE_KEY = "pakkabol.device";
  var memoryDeviceId = null;
  function deviceId() {
    try {
      var saved = localStorage.getItem(DEVICE_KEY);
      if (saved && /^[A-Za-z0-9_-]{16,64}$/.test(saved)) return saved;
    } catch (e) { /* storage blocked: keep an id for this page only */ }
    if (!memoryDeviceId) {
      var bytes = new Uint8Array(16);
      (window.crypto || window.msCrypto).getRandomValues(bytes);
      memoryDeviceId = Array.prototype.map.call(bytes, function (b) {
        return ("0" + b.toString(16)).slice(-2);
      }).join("");
    }
    try { localStorage.setItem(DEVICE_KEY, memoryDeviceId); } catch (e) { /* ignore */ }
    return memoryDeviceId;
  }

  function api(path, options) {
    options = options || {};
    var init = { method: options.method || "GET",
                 headers: { "Accept": "application/json", "X-Device-Id": deviceId() } };
    if (options.body) {
      init.headers["Content-Type"] = "application/json";
      init.body = JSON.stringify(options.body);
    }
    return fetch("/api" + path, init).then(function (res) {
      return res.json().catch(function () { return {}; }).then(function (data) {
        if (!res.ok) {
          var err = new Error((data.error && data.error.code) || ("HTTP " + res.status));
          err.status = res.status;
          err.payload = data.error;
          throw err;
        }
        return data;
      });
    });
  }

  function errorMessage(err) {
    if (err.payload) return err.payload.message_hi + " / " + err.payload.message_en;
    return "Server se sampark nahi hua — internet ya server check karein.";
  }

  // ---------------------------------------------------------------- render
  function focusBox() {
    try { ui.box.focus({ preventScroll: true }); } catch (e) { ui.box.focus(); }
  }

  function render() {
    var env = app.env;
    window.PBCard.render(ui.card, env, {
      onChip: onMissingChip,
      onExample: function (text) { ui.box.value = text; submit(text); }
    });
    var hasState = !!(env && env.state);
    ui.undo.disabled = !(env && env.can_undo);
    ui.speak.disabled = !hasState;
    ui.wa.disabled = !hasState;
    ui.newDeal.hidden = !app.dealId;
    ui.speak.classList.toggle("done", app.heardReadback && hasState);
    if (hasState && env.export) {
      ui.receipt.hidden = false;
      ui.receiptText.textContent = env.export.receipt_text;
    } else {
      ui.receipt.hidden = true;
    }
    ui.download.hidden = true;
  }

  function accept(env) {
    if (env.deal_id) app.dealId = env.deal_id;
    app.env = env;
    app.heardReadback = false;
    ui.readback.hidden = true;
    ui.wa.classList.remove("pulse");
    render();
    save();
  }

  // ---------------------------------------------------------------- submit
  function submit(text) {
    text = (text || "").trim();
    if (!text) {
      toast("Kuch bolo ya likho pehle.");
      focusBox();
      return Promise.resolve();
    }
    if (app.busy) return Promise.resolve();
    app.busy = true;
    ui.parse.disabled = true;
    var body = { transcript: text, deal_id: app.dealId };
    if (app.todayOverride) body.today = app.todayOverride;
    if (ui.phone.value.trim()) body.client_phone = ui.phone.value.trim();
    return api("/parse-commitment", { method: "POST", body: body })
      .then(function (env) {
        accept(env);
        if (env.intent === "no_change") {
          // Keep the words so the user can fix them instead of saying it all again.
          toast("Samajh nahi aaya — kaam aur rakam bolein, jaise: \"TV sahi karna, total 1500, advance 500\"");
        } else {
          ui.box.value = "";
        }
      })
      .catch(function (err) {
        if (err.status === 404) {
          app.dealId = null;
          save();
        }
        toast(errorMessage(err));
      })
      .then(function () {
        app.busy = false;
        ui.parse.disabled = false;
        focusBox();
      });
  }

  function onMissingChip(hint) {
    ui.box.value = hint;
    focusBox();
    ui.box.setSelectionRange(hint.length, hint.length);
    if (window.PBSpeech.recognitionSupported) startListening();
  }

  // ---------------------------------------------------------------- health + demo
  function loadHealth() {
    api("/health").then(function (h) {
      ui.pill.className = "pill";
      ui.pillText.textContent = h.mode_label;
    }).catch(function () {
      ui.pill.className = "pill pill-down";
      ui.pillText.textContent = "Server se sampark nahi — offline";
    });
  }

  function renderChips(presets) {
    ui.chips.textContent = "";
    presets.forEach(function (p) {
      var b = document.createElement("button");
      b.type = "button";
      b.className = "demo-chip";
      var main = document.createElement("span");
      main.className = "chip-main";
      main.textContent = p.label_hi;
      var sub = document.createElement("span");
      sub.className = "chip-sub";
      sub.textContent = CHIP_SUBTITLES[p.id] || (p.label_en || "").replace(/^\S+\s/, "");
      b.appendChild(main);
      b.appendChild(sub);
      b.title = p.transcript;
      b.dataset.preset = p.id;
      b.addEventListener("click", function () {
        ui.box.value = p.transcript;
        submit(p.transcript);
      });
      ui.chips.appendChild(b);
    });
  }

  function loadDemo() {
    renderChips(FALLBACK_PRESETS);
    api("/demo").then(renderChips).catch(function () { /* keep the built-in presets */ });
  }

  // ---------------------------------------------------------------- actions
  function undo() {
    if (!app.dealId) return;
    api("/deals/" + app.dealId + "/undo", { method: "POST" })
      .then(accept)
      .catch(function (err) { toast(errorMessage(err)); })
      .then(focusBox);
  }

  function setSpeakLabel(main, sub) {
    var m = ui.speak.querySelector(".btn-main");
    var s = ui.speak.querySelector(".btn-sub");
    if (m) m.textContent = main; else ui.speak.textContent = main;
    if (s) s.textContent = sub;
  }

  function speak() {
    var env = app.env;
    if (!env || !env.readback) return;
    if (window.PBSpeech.isSpeaking()) {
      window.PBSpeech.cancel();
      setSpeakLabel(SPEAK_LABEL, SPEAK_SUB);
      return;
    }
    ui.readback.textContent = env.readback.display_text;
    ui.readback.hidden = false;
    var finish = function () {
      setSpeakLabel(SPEAK_LABEL, SPEAK_SUB);
      app.heardReadback = true;
      ui.speak.classList.add("done");
      ui.wa.classList.remove("pulse");
      void ui.wa.offsetWidth;
      ui.wa.classList.add("pulse");
    };
    window.PBSpeech.speak(env.readback.tts_text, {
      onStart: function () { setSpeakLabel("⏹ Stop", "Stop speaking"); },
      onEnd: finish,
      onNoVoice: function () {
        toast("Hindi awaaz nahi mili — upar likha hua padh lein.");
        finish();
      }
    });
  }

  function openWhatsApp(url) {
    // window.open(..., "noopener") always returns null, so use a link click instead.
    var a = document.createElement("a");
    a.href = url;
    a.target = "_blank";
    a.rel = "noopener noreferrer";
    document.body.appendChild(a);
    a.click();
    document.body.removeChild(a);
  }

  function sendWhatsApp() {
    var env = app.env;
    if (!env || !env.export) return;
    var go = function () {
      var phone = ui.phone.value.trim();
      if (phone && app.dealId) {
        // The number goes in the body: servers write every URL to their logs.
        api("/deals/" + app.dealId + "/export", { method: "POST", body: { client_phone: phone } })
          .then(function (ex) { openWhatsApp(ex.wa_url); })
          .catch(function () { openWhatsApp(env.export.wa_url); });
      } else {
        openWhatsApp(env.export.wa_url);
      }
    };
    if (!app.heardReadback) {
      toast("Pehle sun lein?", { label: "Phir bhi bhejein", run: go });
      return;
    }
    go();
  }

  function copyReceiptText() {
    if (!app.env || !app.env.export) return;
    window.PBReceipt.copyText(app.env.export.receipt_text).then(function (ok) {
      toast(ok ? "Receipt copy ho gayi." : "Copy nahi hua — text select karke copy karein.");
    });
  }

  function copyReceiptImage() {
    if (!app.env || !app.env.export) return;
    var ex = app.env.export;
    window.PBReceipt.copyImage(ex.receipt_text, ex.ref).then(function (res) {
      if (res.copied) {
        toast("Receipt image copy ho gayi.");
        return;
      }
      ui.download.href = res.url;
      ui.download.download = res.filename;
      ui.download.hidden = false;
      toast("Image taiyaar — download link se save karein.");
    }).catch(function () { toast("Image nahi ban paayi."); });
  }

  function newDeal() {
    app.dealId = null;
    app.env = null;
    app.heardReadback = false;
    ui.readback.hidden = true;
    render();
    save();
    toast("Naya deal — client ka naam aur kaam bolein.");
    focusBox();
  }

  // ---------------------------------------------------------------- mic
  function setMicState(state) {
    ui.mic.classList.toggle("listening", state === "listening");
    ui.mic.classList.toggle("unsupported", state === "unsupported");
    ui.box.classList.toggle("listening", state === "listening");
    ui.mic.setAttribute("aria-pressed", state === "listening" ? "true" : "false");
    ui.mic.setAttribute("aria-label", state === "listening" ? "Sunna band karein" : "Bolna shuru karein");
  }

  function startListening() {
    var prefix = ui.box.value && !/\s$/.test(ui.box.value) ? ui.box.value + " " : ui.box.value;
    var ok = window.PBSpeech.start({
      lang: app.lang,
      onInterim: function (t) { ui.box.value = prefix + t; },
      onFinal: function (t) {
        ui.box.value = prefix + t;
        submit(ui.box.value);
      },
      onError: function (code, message) {
        if (message) toast(message);
      },
      onEnd: function () { setMicState("idle"); }
    });
    if (ok) setMicState("listening");
  }

  function toggleMic() {
    if (!window.PBSpeech.recognitionSupported) {
      toast("Is browser mein mic nahi hai — keyboard ka mic ya Wispr Flow use karein");
      focusBox();
      return;
    }
    if (window.PBSpeech.isListening()) {
      window.PBSpeech.stop();
      return;
    }
    startListening();
  }

  function toggleLang() {
    app.lang = app.lang === "hi-IN" ? "en-IN" : "hi-IN";
    ui.lang.textContent = app.lang;
    ui.box.setAttribute("lang", app.lang);
    save();
  }

  // ---------------------------------------------------------------- history sheet
  function el(tag, cls, text) {
    var n = document.createElement(tag);
    if (cls) n.className = cls;
    if (text !== undefined) n.textContent = text;
    return n;
  }

  function timeLabel(iso) {
    try {
      return new Date(iso).toLocaleString("en-IN", { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" });
    } catch (e) { return iso; }
  }

  function openSheet() {
    ui.sheet.hidden = false;
    ui.backdrop.hidden = false;
    renderHistory();
    ui.sheetClose.focus();
  }

  function closeSheet() {
    ui.sheet.hidden = true;
    ui.backdrop.hidden = true;
    focusBox();
  }

  function renderHistory() {
    var body = ui.sheetBody;
    body.textContent = "";
    var env = app.env;
    var hist = (env && env.history) || [];
    body.appendChild(el("h3", null, "Is deal ke versions"));
    if (!hist.length) body.appendChild(el("p", "hist-meta", "Abhi koi history nahi."));
    var list = el("ul", "hist-list");
    hist.slice().reverse().forEach(function (h) {
      var li = el("li");
      var b = el("button", "hist-btn" + (h.undone ? " undone" : ""));
      b.type = "button";
      var top = el("div", "hist-top");
      top.appendChild(el("span", null, "V" + h.version + (h.revision ? " · sudhaar " + h.revision : "") +
        (h.undone ? " (undo)" : "")));
      top.appendChild(el("span", "hist-meta", h.ref));
      b.appendChild(top);
      b.appendChild(el("div", "hist-meta", h.intent + " · " + timeLabel(h.created_at)));
      b.appendChild(el("div", "hist-snippet", h.transcript));
      b.addEventListener("click", function () { showSnapshot(h); });
      li.appendChild(b);
      list.appendChild(li);
    });
    body.appendChild(list);

    body.appendChild(el("h3", null, "Saare deals"));
    var deals = el("ul", "hist-list");
    deals.appendChild(el("li", "hist-meta", "Load ho raha hai…"));
    body.appendChild(deals);
    api("/deals").then(function (rows) {
      deals.textContent = "";
      if (!rows.length) deals.appendChild(el("li", "hist-meta", "Koi deal nahi."));
      rows.forEach(function (d) {
        var li = el("li");
        var b = el("button", "hist-btn" + (d.deal_id === app.dealId ? " active" : ""));
        b.type = "button";
        var top = el("div", "hist-top");
        top.appendChild(el("span", null, d.client_name || "(naam nahi)"));
        top.appendChild(el("span", null, d.current_total !== null ? window.PBCard.inr(d.current_total) : "—"));
        b.appendChild(top);
        b.appendChild(el("div", "hist-meta", "V" + d.version + " · " + timeLabel(d.updated_at)));
        b.addEventListener("click", function () { switchDeal(d.deal_id); });
        li.appendChild(b);
        deals.appendChild(li);
      });
    }).catch(function () {
      deals.textContent = "";
      deals.appendChild(el("li", "hist-meta", "Deals load nahi hue (offline?)."));
    });
  }

  function showSnapshot(h) {
    var body = ui.sheetBody;
    body.textContent = "";
    var back = el("button", "btn btn-ghost back-btn", "← Wapas history");
    back.type = "button";
    back.addEventListener("click", renderHistory);
    body.appendChild(back);
    body.appendChild(el("p", "hist-meta", "Sirf dekhne ke liye · " + h.ref + " · " + h.transcript));
    var holder = el("div");
    body.appendChild(holder);
    if (!h.state) {
      holder.appendChild(el("p", "hist-meta", "Is version ka data nahi mila."));
      return;
    }
    window.PBCard.render(holder, { state: h.state, aux: h.aux || {}, version: h.version,
      revision: h.revision, changes: [], warnings: [], trace: [] }, { readOnly: true });
    back.focus();
  }

  function switchDeal(dealId) {
    api("/deals/" + dealId).then(function (env) {
      accept(env);
      closeSheet();
      toast("Deal badla: " + ((env.state && env.state.client_name) || dealId));
    }).catch(function (err) { toast(errorMessage(err)); });
  }

  // ---------------------------------------------------------------- boot
  function bind() {
    ui.box.addEventListener("keydown", function (e) {
      if (e.key === "Enter" && !e.shiftKey && !e.isComposing) {
        e.preventDefault();
        submit(ui.box.value);
      }
    });
    ui.parse.addEventListener("click", function () { submit(ui.box.value); });
    ui.newDeal.addEventListener("click", newDeal);
    ui.undo.addEventListener("click", undo);
    ui.speak.addEventListener("click", speak);
    ui.wa.addEventListener("click", sendWhatsApp);
    ui.copyText.addEventListener("click", copyReceiptText);
    ui.copyImage.addEventListener("click", copyReceiptImage);
    ui.mic.addEventListener("click", toggleMic);
    ui.lang.addEventListener("click", toggleLang);
    ui.historyBtn.addEventListener("click", openSheet);
    ui.sheetClose.addEventListener("click", closeSheet);
    ui.backdrop.addEventListener("click", closeSheet);
    ui.phone.addEventListener("change", save);
    document.addEventListener("keydown", function (e) {
      if (e.key === "Escape" && !ui.sheet.hidden) closeSheet();
    });
  }

  function restore() {
    var saved = load();
    if (saved) {
      app.dealId = saved.active_deal_id || null;
      app.env = saved.last_response || null;
      if (saved.lang) { app.lang = saved.lang; ui.lang.textContent = app.lang; }
      if (saved.phone) ui.phone.value = saved.phone;
    }
    render();
    if (app.dealId) {
      api("/deals/" + app.dealId).then(function (env) {
        app.env = env;
        render();
        save();
      }).catch(function (err) {
        if (err.status === 404) { app.dealId = null; app.env = null; render(); save(); }
      });
    }
  }

  function registerWorker() {
    if ("serviceWorker" in navigator && window.isSecureContext) {
      window.addEventListener("load", function () {
        navigator.serviceWorker.register("/sw.js").catch(function () { /* app works without it */ });
      });
    }
  }

  bind();
  if (!window.PBSpeech.recognitionSupported) setMicState("unsupported");
  restore();
  loadHealth();
  loadDemo();
  registerWorker();
  focusBox();
})();
