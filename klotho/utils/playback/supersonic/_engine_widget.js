// SuperSonic standalone playback widget — a thin consumer of the shared
// KlothoPlaybackBridge (engine lifecycle, scheduler, control-buffer
// preload all live in the bridge; this file only wires the buttons).
// Python replaces: __WID__, __EVENTS_JSON__, __NEEDED_JSON__,
//                  __SS_CONFIG_JSON__, __META_JSON__,
//                  __CONTROL_DATA_JSON__, __SAMPLES_JSON__,
//                  __MANIFEST_JSON__, __RING_TIME__,
//                  __LOOP_MODE__, __LOOP_COUNT__, __LOOP_ENABLED__

(function __klothoSSInit___WID__() {
    var wid = "__WID__";
    var toggleBtn = document.getElementById(wid + "_toggle");
    if (!toggleBtn) {
        setTimeout(__klothoSSInit___WID__, 50);
        return;
    }
    var iconEl = document.getElementById(wid + "_icon");
    var loopBtn = document.getElementById(wid + "_loop");
    var loopSvg = document.getElementById(wid + "_loop_svg");

    var loopCtl = KlothoLoopControl(loopBtn, loopSvg, "__LOOP_MODE__", "__LOOP_COUNT__",
                                    "__LOOP_ENABLED__" === "true");
    var bridge = globalThis.KlothoPlaybackBridge({
        audioPayload: { events: __EVENTS_JSON__ },
        ringTime: __RING_TIME__,
        neededSynthdefs: __NEEDED_JSON__,
        sampleAssets: __SAMPLES_JSON__,
        controlData: __CONTROL_DATA_JSON__,
        meta: __META_JSON__,
        ssConfig: __SS_CONFIG_JSON__,
        manifest: __MANIFEST_JSON__,
    });

    function setPlayIcon() {
        iconEl.style.cssText =
            "width:0;height:0;border-top:7px solid transparent;"
            + "border-bottom:7px solid transparent;border-left:12px solid #4ade80;"
            + "border-right:none;margin-left:3px;background:none";
    }

    function setStopIcon() {
        iconEl.style.cssText =
            "width:12px;height:12px;border:none;border-radius:2px;"
            + "margin-left:0;background:#ef4444";
    }

    // A refused play (a speaker array the decoder family cannot serve, a
    // SynthDef this page never received, exhausted private audio buses) used
    // to reach only the browser devtools console: the button flipped to
    // "stop", nothing sounded, and nothing said why. Put the reason on the
    // control bar, next to the button that was pressed. The full text goes
    // in the tooltip — these refusals are a paragraph long by design, and
    // the first sentence is the part that identifies the problem.
    var errEl = null;
    function showError(msg) {
        var bar = document.getElementById(wid);
        if (!bar) return;
        if (!errEl) {
            errEl = document.createElement("span");
            errEl.id = wid + "_err";
            errEl.style.cssText = "color:#ef4444;font-size:11px;line-height:1.25;"
                + "max-width:360px;white-space:normal;";
            bar.appendChild(errEl);
        }
        var full = String(msg);
        var brief = full.replace(/^\[Klotho\]\s*/, "");
        var stop = brief.indexOf(". ");
        if (stop > 0) brief = brief.slice(0, stop + 1);
        else if (brief.length > 180) brief = brief.slice(0, 180) + "\u2026";
        errEl.textContent = brief;
        errEl.title = full;
        errEl.style.display = "";
    }

    function clearError() {
        if (errEl) errEl.style.display = "none";
    }

    // The icon re-arms at onIdle — finish + ring-out + teardown — so
    // "play" never shows while tails still ring. `ringing` marks that
    // window: a press during it STOPS (cuts the tails and re-arms) — a
    // button showing "stop" must never produce more sound. Restart is
    // stop then play; both presses are fast.
    var ringing = false;
    function doPlay() {
        if (!bridge.hasPlayableEvents()) return;
        clearError();
        setStopIcon();
        ringing = false;
        bridge.play(null, {
            loop: loopCtl.schedulerValue(),
            onFinish: function() { ringing = true; },
            onIdle: function() { ringing = false; setPlayIcon(); },
            onError: showError,
        });
    }

    loopCtl.onToggle = function() {
        if (bridge.isRecording && bridge.isRecording()) return;
        if (bridge.isPlaying()) {
            doPlay();
        }
    };

    // Eager warm-up: boot + defs + samples + control-buffer preload start
    // immediately; the (initially disabled/greyed) play button enables
    // when the engine is ready.
    KlothoGateToggle(toggleBtn, bridge.ensureReady());

    toggleBtn.addEventListener("click", async function() {
        // Stopping while recording cancels the recording (capture is
        // discarded); the record flow resets its own visuals when its
        // promise resolves null. During the ring-out (`ringing`) the
        // same press cuts the tails — stop means STOP.
        if (bridge.isPlaying() || ringing
            || (bridge.isRecording && bridge.isRecording())) {
            // stop() drains frees through a bounded fence before flushing
            // the queue; the engine-side cut is already in flight, so flip
            // the icon immediately and settle again once the drain
            // resolves.
            var stopping = bridge.stop();
            ringing = false;
            setPlayIcon();
            await stopping;
            setPlayIcon();
            return;
        }
        // A failed session boot leaves a resolved-null promise behind;
        // clearing it lets ensureReady retry the boot from scratch.
        var _ss = globalThis.__klothoSonic;
        if (_ss && !_ss.instance && _ss.promise) { _ss.promise = null; }
        var ok = await bridge.ensureReady();
        if (!ok) return;
        await bridge.resumeAudio();
        doPlay();
    });

    // Record button (present only when the widget was built with
    // record=True — the controller keys off element presence).
    var recBtn = document.getElementById(wid + "_rec");
    if (recBtn && typeof bridge.record === "function") {
        var stemsBox = document.getElementById(wid + "_stems");
        var binauralBox = document.getElementById(wid + "_binaural");
        var dlEl = document.getElementById(wid + "_dl");
        var recReady = bridge.ensureReady();
        KlothoGateToggle(recBtn, recReady);
        // A page whose engine was booted by a stale pre-10.16 output has
        // no stem output channels; say so on the control, not just the
        // console.
        if (stemsBox && typeof bridge.stemCapacity === "function") {
            recReady.then(function(ok) {
                if (ok && bridge.stemCapacity() === 0) {
                    stemsBox.disabled = true;
                    stemsBox.checked = false;
                    var lbl = stemsBox.parentElement;
                    if (lbl) {
                        lbl.style.opacity = "0.4";
                        lbl.title = "Stems need a page reload: this page's "
                            + "audio engine was started by an output saved "
                            + "with an older Klotho.";
                    }
                }
            });
        }
        recBtn.addEventListener("click", async function() {
            if (bridge.isPlaying() || bridge.isRecording()) return;
            var _ss = globalThis.__klothoSonic;
            if (_ss && !_ss.instance && _ss.promise) { _ss.promise = null; }
            var ok = await bridge.ensureReady();
            if (!ok || !bridge.hasPlayableEvents()) return;
            await bridge.resumeAudio();
            setStopIcon();
            recBtn.style.background = "#7f1d1d";
            recBtn.style.opacity = "1";
            loopBtn.disabled = true;
            loopBtn.style.opacity = "0.3";
            clearError();
            var result = await bridge.record(null, {
                stems: !!(stemsBox && stemsBox.checked),
                binaural: !!(binauralBox && binauralBox.checked),
                onError: showError,
            });
            recBtn.style.background = "#16213e";
            loopBtn.disabled = false;
            loopCtl.sync();
            setPlayIcon();
            if (result && result.files && globalThis.KlothoRecorder) {
                globalThis.KlothoRecorder.deliver(result.files, dlEl);
            }
        });
    }

    var _orphanCheckId = setInterval(function() {
        if (toggleBtn && !toggleBtn.isConnected) {
            bridge.stop();
            bridge.releaseControlPreload();
            clearInterval(_orphanCheckId);
        }
    }, 1000);
})();
