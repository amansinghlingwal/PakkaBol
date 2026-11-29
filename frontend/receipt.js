/* Receipt image (canvas) + copy helpers. Exposes window.PBReceipt. */
(function () {
  "use strict";

  var FONT = 'system-ui, "Noto Sans Devanagari", sans-serif';
  var WIDTH = 640;
  var PAD = 32;
  var LINE = 34;
  var COLORS = { text: "#111111", muted: "#5A5A5A", green: "#0A7D32", red: "#B3261E", amber: "#8A5A00", line: "#D9D4C7" };

  /** Copy plain text; falls back to a hidden textarea + execCommand. */
  function copyText(text) {
    if (navigator.clipboard && window.isSecureContext) {
      return navigator.clipboard.writeText(text).then(function () { return true; }, function () { return legacyCopy(text); });
    }
    return Promise.resolve(legacyCopy(text));
  }

  function legacyCopy(text) {
    var ta = document.createElement("textarea");
    ta.value = text;
    ta.setAttribute("readonly", "");
    ta.style.position = "fixed";
    ta.style.opacity = "0";
    document.body.appendChild(ta);
    ta.select();
    var ok = false;
    try { ok = document.execCommand("copy"); } catch (e) { ok = false; }
    document.body.removeChild(ta);
    return ok;
  }

  /** Split a line into runs of {text, bold, strike} using WhatsApp *bold* / ~strike~ markup. */
  function runs(line) {
    var out = [];
    var re = /(\*[^*]+\*|~[^~]+~)/g;
    var last = 0;
    var m;
    while ((m = re.exec(line)) !== null) {
      if (m.index > last) out.push({ text: line.slice(last, m.index) });
      var inner = m[0].slice(1, -1);
      out.push(m[0][0] === "*" ? { text: inner, bold: true } : { text: inner, strike: true });
      last = m.index + m[0].length;
    }
    if (last < line.length) out.push({ text: line.slice(last) });
    return out;
  }

  function lineColor(line) {
    if (line.indexOf("➕") !== -1) return COLORS.green;
    if (line.indexOf("✖") !== -1) return COLORS.red;
    if (line.indexOf("⚠") !== -1) return COLORS.amber;
    if (line.indexOf("wahi / unchanged") !== -1) return COLORS.muted;
    return COLORS.text;
  }

  /** Greedy word wrap of runs into lines no wider than maxWidth. */
  function wrapRuns(ctx, parts, maxWidth, size) {
    var lines = [[]];
    var width = 0;
    parts.forEach(function (part) {
      var words = part.text.split(/(\s+)/);
      words.forEach(function (w) {
        if (!w) return;
        ctx.font = (part.bold ? "700 " : "400 ") + size + "px " + FONT;
        var wWidth = ctx.measureText(w).width;
        if (width + wWidth > maxWidth && width > 0 && w.trim()) {
          lines.push([]);
          width = 0;
        }
        if (width === 0 && !w.trim()) return;
        lines[lines.length - 1].push({ text: w, bold: part.bold, strike: part.strike, width: wWidth });
        width += wWidth;
      });
    });
    return lines;
  }

  /** Draw the receipt on a canvas and return it. */
  function drawReceipt(text, ref) {
    var scale = Math.min(window.devicePixelRatio || 1, 2) || 1;
    var measure = document.createElement("canvas").getContext("2d");
    var size = 20;
    var src = text.split("\n");
    var laidOut = [];
    src.forEach(function (line) {
      var isSep = /^━+$/.test(line);
      var isHead = line.indexOf("PakkaBol") !== -1;
      var lineSize = isHead ? 24 : size;
      if (isSep) { laidOut.push({ sep: true }); return; }
      wrapRuns(measure, runs(line), WIDTH - PAD * 2, lineSize).forEach(function (segs) {
        laidOut.push({ segs: segs, color: lineColor(line), size: lineSize, isRef: line.indexOf("Ref:") === 0 });
      });
    });
    var height = PAD * 2 + laidOut.length * LINE + 24;
    var canvas = document.createElement("canvas");
    canvas.width = WIDTH * scale;
    canvas.height = height * scale;
    var ctx = canvas.getContext("2d");
    ctx.scale(scale, scale);
    ctx.fillStyle = "#F4F1EA";
    ctx.fillRect(0, 0, WIDTH, height);
    ctx.fillStyle = "#FFFFFF";
    roundRect(ctx, 12, 12, WIDTH - 24, height - 24, 18);
    ctx.fill();
    ctx.fillStyle = COLORS.green;
    ctx.fillRect(12, 12, WIDTH - 24, 8);
    ctx.textBaseline = "middle";
    var y = PAD + LINE / 2 + 6;
    laidOut.forEach(function (ln) {
      if (ln.sep) {
        ctx.strokeStyle = COLORS.line;
        ctx.lineWidth = 2;
        ctx.beginPath();
        ctx.moveTo(PAD, y);
        ctx.lineTo(WIDTH - PAD, y);
        ctx.stroke();
        y += LINE;
        return;
      }
      var x = PAD;
      ln.segs.forEach(function (seg) {
        ctx.font = (seg.bold || ln.isRef ? "700 " : "400 ") + ln.size + "px " + FONT;
        ctx.fillStyle = seg.strike ? COLORS.red : ln.isRef ? COLORS.muted : ln.color;
        ctx.fillText(seg.text, x, y);
        var w = ctx.measureText(seg.text).width;
        if (seg.strike && seg.text.trim()) {
          ctx.strokeStyle = COLORS.red;
          ctx.lineWidth = 2;
          ctx.beginPath();
          ctx.moveTo(x, y);
          ctx.lineTo(x + w, y);
          ctx.stroke();
        }
        x += w;
      });
      y += LINE;
    });
    if (ref) {
      ctx.font = "600 13px " + FONT;
      ctx.fillStyle = COLORS.muted;
      ctx.textAlign = "right";
      ctx.fillText("PakkaBol · " + ref, WIDTH - PAD, height - 26);
    }
    return canvas;
  }

  function roundRect(ctx, x, y, w, h, r) {
    ctx.beginPath();
    ctx.moveTo(x + r, y);
    ctx.arcTo(x + w, y, x + w, y + h, r);
    ctx.arcTo(x + w, y + h, x, y + h, r);
    ctx.arcTo(x, y + h, x, y, r);
    ctx.arcTo(x, y, x + w, y, r);
    ctx.closePath();
  }

  function toBlob(canvas) {
    return new Promise(function (resolve) {
      if (canvas.toBlob) canvas.toBlob(function (b) { resolve(b); }, "image/png");
      else resolve(null);
    });
  }

  /**
   * Copy the receipt as a PNG; if the clipboard refuses, return a download URL.
   * Resolves to {copied: bool, url: string|null, filename}.
   */
  function copyImage(text, ref) {
    var canvas = drawReceipt(text, ref);
    var filename = "pakkabol-" + (ref || "receipt") + ".png";
    return toBlob(canvas).then(function (blob) {
      if (!blob) return { copied: false, url: canvas.toDataURL("image/png"), filename: filename };
      var fallback = function () { return { copied: false, url: URL.createObjectURL(blob), filename: filename }; };
      if (navigator.clipboard && navigator.clipboard.write && window.ClipboardItem && window.isSecureContext) {
        return navigator.clipboard.write([new window.ClipboardItem({ "image/png": blob })])
          .then(function () { return { copied: true, url: null, filename: filename }; }, fallback);
      }
      return fallback();
    });
  }

  window.PBReceipt = { copyText: copyText, copyImage: copyImage };
})();
