/* Commitment card rendering. Exposes window.PBCard. All data goes in via textContent. */
(function () {
  "use strict";

  var MISSING = {
    client_name: { label: "Client ka naam", hint: "client naam " },
    work_items: { label: "Kaam ki list", hint: "kaam: wiring aur " },
    current_total: { label: "Total batao", hint: "total " },
    advance_due: { label: "Advance batao", hint: "advance " },
    deadline: { label: "Deadline batao", hint: "deadline agle somwar" }
  };

  var inr = (function () {
    var fmt = null;
    try { fmt = new Intl.NumberFormat("en-IN"); } catch (e) { fmt = null; }
    return function (n) {
      if (n === null || n === undefined) return "";
      var sign = n < 0 ? "-" : "";
      var abs = Math.abs(n);
      return sign + "₹" + (fmt ? fmt.format(abs) : String(abs));
    };
  })();

  function el(tag, cls, text) {
    var node = document.createElement(tag);
    if (cls) node.className = cls;
    if (text !== undefined && text !== null) node.textContent = text;
    return node;
  }

  function change(env, field) {
    var list = (env && env.changes) || [];
    for (var i = 0; i < list.length; i++) if (list[i].field === field) return list[i];
    return null;
  }

  function hasWarning(env, code) {
    return ((env && env.warnings) || []).some(function (w) { return w.code === code; });
  }

  function row(label, valueNode) {
    var r = el("div", "row");
    r.appendChild(el("span", "row-label", label));
    var v = el("span", "row-value");
    v.appendChild(valueNode);
    r.appendChild(v);
    return r;
  }

  function oldNew(oldText, newText, newClass) {
    var frag = document.createDocumentFragment();
    frag.appendChild(el("s", "old", oldText));
    frag.appendChild(el("span", "arrow", "→"));
    frag.appendChild(el("span", newClass || "new", newText));
    return frag;
  }

  function header(state, env) {
    var head = el("div", "card-head");
    var name = (state.client_name || "").trim();
    var client = el("h2", "client" + (name ? "" : " missing"));
    var initial = el("span", "monogram", name ? name.charAt(0).toUpperCase() : "?");
    initial.setAttribute("aria-hidden", "true");
    client.appendChild(initial);
    client.appendChild(el("span", "client-name", name || "Client ka naam?"));
    head.appendChild(client);
    var versions = el("div", "versions");
    var v = env.version || 1;
    if (v > 1) {
      versions.appendChild(el("span", "vpill", "V" + (v - 1)));
      versions.appendChild(el("span", "arrow", "→"));
    }
    versions.appendChild(el("span", "vpill now", "V" + v));
    if (env.revision > 0) versions.appendChild(el("span", "rev", "· sudhaar " + env.revision));
    head.appendChild(versions);
    return head;
  }

  function items(state) {
    var list = el("ul", "items");
    state.work_items.forEach(function (it) {
      var li = el("li", "item " + it.status);
      var badge = it.status === "added" ? "➕ Naya" : it.status === "removed" ? "✖ Hata" : "= Wahi";
      li.appendChild(el("span", "badge", badge));
      li.appendChild(el("span", "name", it.item));
      var amt = "";
      if (it.status === "added" && it.delta_amount > 0) amt = "+" + inr(it.delta_amount);
      if (it.status === "removed" && it.delta_amount < 0) amt = "−" + inr(-it.delta_amount);
      li.appendChild(el("span", "amt", amt));
      list.appendChild(li);
    });
    return list;
  }

  function totalRow(state, env) {
    var cur = state.current_total;
    var prev = state.previous_total;
    var value;
    if (cur === null || cur === undefined) {
      value = el("span", "not-set", "Tay nahi");
    } else if (prev !== null && prev !== undefined && prev !== cur) {
      value = el("span");
      value.appendChild(el("s", "old", inr(prev)));
      value.appendChild(el("span", "arrow", "→"));
      value.appendChild(el("span", "total-now", inr(cur)));
    } else {
      value = el("span", "total-now", inr(cur));
    }
    var r = row("Kul", value);
    r.className += " row-total";
    if (hasWarning(env, "DELTA_UNATTRIBUTED") && prev !== null && cur !== null) {
      var d = cur - prev;
      var line = el("div", "delta-line", "Kul badlav " + (d >= 0 ? "+" : "−") + inr(Math.abs(d)));
      line.style.flexBasis = "100%";
      line.style.textAlign = "right";
      r.appendChild(line);
    }
    return r;
  }

  function advanceRow(state, aux, env) {
    var adv = state.advance_due;
    var wrap = el("span");
    if (adv === null || adv === undefined) {
      wrap.appendChild(el("span", "not-set", "Tay nahi"));
    } else if (adv === 0) {
      wrap.appendChild(el("span", null, "Advance nahi"));
    } else {
      wrap.appendChild(el("strong", null, inr(adv)));
    }
    var due = aux && aux.advance_due_by ? aux.advance_due_by.display : "";
    var ch = change(env, "advance_due_by");
    if (ch && ch.old && ch.new) {
      wrap.appendChild(el("br"));
      wrap.appendChild(oldNew(ch.old, ch.new + " tak"));
    } else if (due) {
      wrap.appendChild(el("br"));
      wrap.appendChild(el("span", ch ? "new" : null, due + " tak"));
    }
    return row("Advance", wrap);
  }

  function deadlineRow(state, env) {
    var ch = change(env, "deadline");
    var value;
    if (!state.deadline) value = el("span", "not-set", "Tay nahi");
    else if (ch && ch.old) value = oldNew(ch.old, ch.new);
    else value = el("span", ch ? "new" : null, state.deadline);
    return row("Deadline", value);
  }

  function missingChips(state, onChip) {
    var wrap = el("div", "missing-chips");
    (state.missing_fields || []).forEach(function (key) {
      var meta = MISSING[key];
      if (!meta) return;
      var b = el("button", "missing-chip", meta.label);
      b.type = "button";
      b.addEventListener("click", function () { if (onChip) onChip(meta.hint, key); });
      wrap.appendChild(b);
    });
    return wrap;
  }

  function warnings(env) {
    var frag = document.createDocumentFragment();
    ((env && env.warnings) || []).forEach(function (w) {
      var box = el("div", "warning");
      box.setAttribute("role", "note");
      box.appendChild(el("p", "hi", "⚠ " + w.message_hi));
      box.appendChild(el("p", "en", w.message_en));
      frag.appendChild(box);
    });
    return frag;
  }

  function trace(env) {
    var lines = (env && env.trace) || [];
    var d = el("details", "trace");
    d.appendChild(el("summary", null, "Kaise samjha?"));
    var ol = el("ol");
    lines.forEach(function (t) { ol.appendChild(el("li", null, t)); });
    if (!lines.length) ol.appendChild(el("li", null, "—"));
    d.appendChild(ol);
    return d;
  }

  var EXAMPLE = "Sharma ji ke ghar ka kaam — bathroom ki tile aur geyser fitting, " +
    "total 12 hazar, advance 3 hazar kal tak";

  /** First-run state: what to say, what you get, and one sample to try. */
  function emptyState(opts) {
    var box = el("div", "card-empty");
    box.appendChild(el("p", "empty-title", "Pehla deal bolo"));
    box.appendChild(el("p", "empty-sub", "Your first deal will appear here"));
    var steps = el("ul", "empty-steps");
    [["Bolo", "client, kaam, rakam, advance aur date", "say the deal in Hinglish"],
     ["Dekho", "har badlav V1 → V2 mein, purana kata hua", "every change tracked"],
     ["Pakka karo", "Hindi mein sun kar, WhatsApp par bhejo", "confirm and send"]]
      .forEach(function (s) {
        var li = el("li");
        li.appendChild(el("strong", null, s[0]));
        li.appendChild(el("span", "step-hi", s[1]));
        li.appendChild(el("span", "step-en", s[2]));
        steps.appendChild(li);
      });
    box.appendChild(steps);
    var sample = el("p", "empty-sample");
    sample.appendChild(el("span", "sample-label", "Jaise:"));
    sample.appendChild(el("q", null, EXAMPLE));
    box.appendChild(sample);
    if (opts.onExample) {
      var b = el("button", "btn btn-secondary example-btn");
      b.type = "button";
      b.appendChild(el("span", "btn-main", "Yeh example chalao"));
      b.appendChild(el("span", "btn-sub", "Try this sample deal"));
      b.addEventListener("click", function () { opts.onExample(EXAMPLE); });
      box.appendChild(b);
    }
    return box;
  }

  /** Receipt reference: every saved version is hash-chained. */
  function refLine(env) {
    var line = el("p", "card-ref");
    line.appendChild(el("span", "ref-code", env.export.ref));
    line.appendChild(el("span", null, " · har version hash-chained, badla nahi ja sakta"));
    return line;
  }

  /**
   * Render an envelope (or a history snapshot) into `container`.
   * opts: {onChip(hint, field), onExample(text), readOnly}
   */
  function render(container, env, opts) {
    opts = opts || {};
    container.textContent = "";
    var state = env && env.state;
    if (!state) {
      container.appendChild(emptyState(opts));
      return;
    }
    var card = el("article", "card" + (opts.readOnly ? " readonly" : ""));
    card.appendChild(header(state, env));
    card.appendChild(items(state));
    card.appendChild(totalRow(state, env));
    card.appendChild(advanceRow(state, env.aux || {}, env));
    card.appendChild(deadlineRow(state, env));
    if (!opts.readOnly) {
      if ((state.missing_fields || []).length) card.appendChild(missingChips(state, opts.onChip));
      card.appendChild(warnings(env));
      card.appendChild(trace(env));
      if (env.export && env.export.ref) card.appendChild(refLine(env));
    }
    container.appendChild(card);
  }

  window.PBCard = { render: render, inr: inr };
})();
