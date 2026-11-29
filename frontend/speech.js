/* SpeechRecognition + speechSynthesis wrappers. Exposes window.PBSpeech. */
(function () {
  "use strict";

  var Recognition = window.SpeechRecognition || window.webkitSpeechRecognition || null;
  var synth = window.speechSynthesis || null;
  var recognizer = null;
  var listening = false;
  var speaking = false;

  var ERROR_TEXT = {
    "not-allowed": "Mic ki permission nahi mili — browser settings mein allow karein.",
    "service-not-allowed": "Mic ki permission nahi mili — browser settings mein allow karein.",
    "no-speech": "Kuch sunai nahi diya — dobara bolein.",
    "network": "Mic ke liye network chahiye — keyboard ka mic ya Wispr Flow use karein.",
    "audio-capture": "Mic nahi mila — keyboard ka mic ya Wispr Flow use karein.",
    "aborted": ""
  };

  /** Start one recognition session. opts: {lang, onInterim, onFinal, onError, onEnd}. */
  function start(opts) {
    if (!Recognition) {
      if (opts.onError) opts.onError("unsupported", "");
      return false;
    }
    stop();
    recognizer = new Recognition();
    recognizer.lang = opts.lang || "hi-IN";
    recognizer.continuous = false;
    recognizer.interimResults = true;
    recognizer.maxAlternatives = 1;
    var finalText = "";
    recognizer.onresult = function (event) {
      var interim = "";
      for (var i = event.resultIndex; i < event.results.length; i++) {
        var res = event.results[i];
        if (res.isFinal) finalText += res[0].transcript;
        else interim += res[0].transcript;
      }
      if (opts.onInterim) opts.onInterim((finalText + " " + interim).trim());
    };
    recognizer.onerror = function (event) {
      if (opts.onError) opts.onError(event.error, ERROR_TEXT[event.error] || "Mic mein dikkat aayi — dobara koshish karein.");
    };
    recognizer.onend = function () {
      listening = false;
      recognizer = null;
      if (finalText.trim() && opts.onFinal) opts.onFinal(finalText.trim());
      if (opts.onEnd) opts.onEnd();
    };
    try {
      recognizer.start();
      listening = true;
      return true;
    } catch (err) {
      listening = false;
      if (opts.onError) opts.onError("start-failed", "Mic shuru nahi hua — dobara tap karein.");
      return false;
    }
  }

  /** Stop listening (the final result, if any, still arrives via onFinal). */
  function stop() {
    if (recognizer) {
      try { recognizer.stop(); } catch (err) { /* already stopped */ }
    }
  }

  /** Resolve the voice list, waiting briefly for `voiceschanged` on first use. */
  function loadVoices() {
    return new Promise(function (resolve) {
      if (!synth) return resolve([]);
      var voices = synth.getVoices();
      if (voices.length) return resolve(voices);
      var done = false;
      var finish = function () {
        if (done) return;
        done = true;
        synth.removeEventListener && synth.removeEventListener("voiceschanged", finish);
        resolve(synth.getVoices());
      };
      if (synth.addEventListener) synth.addEventListener("voiceschanged", finish);
      setTimeout(finish, 1500);
    });
  }

  /** Pick a hi-* voice, then en-IN, then the default (null). */
  function pickVoice(voices) {
    var byPrefix = function (prefix) {
      for (var i = 0; i < voices.length; i++) {
        if ((voices[i].lang || "").toLowerCase().replace("_", "-").indexOf(prefix) === 0) return voices[i];
      }
      return null;
    };
    return byPrefix("hi") || byPrefix("en-in") || null;
  }

  /**
   * Speak text in hi-IN. opts: {onStart, onEnd, onNoVoice}. onNoVoice fires when
   * TTS is unavailable or no voice exists, so the caller can show the text instead.
   */
  function speak(text, opts) {
    opts = opts || {};
    if (!synth || typeof window.SpeechSynthesisUtterance === "undefined") {
      if (opts.onNoVoice) opts.onNoVoice();
      return Promise.resolve(false);
    }
    cancel();
    return loadVoices().then(function (voices) {
      var voice = pickVoice(voices);
      if (!voices.length) {
        if (opts.onNoVoice) opts.onNoVoice();
        return false;
      }
      var u = new SpeechSynthesisUtterance(text);
      u.lang = voice && voice.lang.toLowerCase().indexOf("hi") === 0 ? voice.lang : "hi-IN";
      if (voice) u.voice = voice;
      u.rate = 0.95;
      u.onstart = function () { speaking = true; if (opts.onStart) opts.onStart(); };
      var end = function (ok) {
        return function () { speaking = false; if (opts.onEnd) opts.onEnd(ok); };
      };
      u.onend = end(true);
      u.onerror = end(false);
      speaking = true;
      synth.speak(u);
      return !!voice;
    });
  }

  /** Stop any speech in progress. */
  function cancel() {
    if (synth && (synth.speaking || synth.pending)) synth.cancel();
    speaking = false;
  }

  window.PBSpeech = {
    recognitionSupported: !!Recognition,
    start: start,
    stop: stop,
    speak: speak,
    cancel: cancel,
    isListening: function () { return listening; },
    isSpeaking: function () { return speaking; }
  };
})();
