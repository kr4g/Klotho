(
// mixer_synthdefs.scd -- the channel strip, sends, parallel sums, and the
// effects that listen to a second channel.
//
// Compile without a display (writes only the defs named here):
//   QT_QPA_PLATFORM=offscreen sclang mixer_synthdefs.scd
// then run scripts/regenerate_manifest.py.
//
// INFRA (instantiated by scheduler_score.js, never by a score):
//   __klStrip        fader, width and position of one stereo channel
//   __klSend         adds a copy of one bus to another, at a level
//   __klMix          equal-power crossfade of two buses into a third
//   __klEnvSmooth    __klEnvCtrl without the 30 ms sample-and-hold
//
// None of them writes to the bus it reads. __busRouter does (ReplaceOut on
// inBus), which is why a tap placed after it hears the post-fader signal and
// a pre-fader send could not be built on it.
var outputDir = thisProcess.nowExecutingPath.dirname +/+ "synthdefs";
var fxDir = outputDir +/+ "effects";
var infraDir = outputDir +/+ "infra";

// Width first, then position; both are exact no-ops at their defaults.
//   L = (1+w)/2 * l + (1-w)/2 * r      (mid/side: the middle never changes)
//   law 0 "balance": the near side stays at 0 dB, the far side fades along a
//                    quarter cosine
//   law 1 "power":   sqrt(2)*cos / sqrt(2)*sin: 0 dB at centre, +3 dB hard
// postBus carries the finished channel for sends, stems and nothing else;
// `direct` is the output to outBus alone, so a channel can be heard only
// through its sends (solo on a return) without silencing them.
SynthDef(\__klStrip, { |inBus=0, outBus=0, postBus=0, gain=1, pan=0, width=1, law=0, mute=0, direct=1|
    var in, l, r, w, p, a, left, right, level, sig;
    in = In.ar(inBus, 2);
    w = Lag.kr(width.clip(0, 2), 0.02);
    p = Lag.kr(pan.clip(-1, 1), 0.02);
    level = Lag.kr(gain.max(0) * (1 - mute.clip(0, 1)), 0.02);
    l = (in[0] * (1 + w) * 0.5) + (in[1] * (1 - w) * 0.5);
    r = (in[1] * (1 + w) * 0.5) + (in[0] * (1 - w) * 0.5);
    a = (p + 1) * (pi / 4);
    left  = Select.kr(law, [cos(p.max(0) * (pi / 2)),     2.sqrt * cos(a)]);
    right = Select.kr(law, [cos(p.neg.max(0) * (pi / 2)), 2.sqrt * sin(a)]);
    sig = [l * left, r * right] * level;
    Out.ar(postBus, sig);
    Out.ar(outBus, sig * direct);
}).writeDefFile(infraDir);

SynthDef(\__klSend, { |inBus=0, outBus=0, gain=1, mute=0|
    Out.ar(outBus, In.ar(inBus, 2) * Lag.kr(gain.max(0) * (1 - mute.clip(0, 1)), 0.02));
}).writeDefFile(infraDir);

SynthDef(\__klMix, { |dryBus=0, wetBus=0, outBus=0, mix=0.5|
    var a = Lag.kr(mix.clip(0, 1), 0.02) * (pi / 2);
    Out.ar(outBus, (In.ar(dryBus, 2) * cos(a)) + (In.ar(wetBus, 2) * sin(a)));
}).writeDefFile(infraDir);

// For the desk and for effects, whose controls are read directly. Notes keep
// __klEnvCtrl: their parameters glide through VarLag, which never re-arms on
// a bus that moves every control block (see klotho_synthdefs.scd).
SynthDef(\__klEnvSmooth, { |bufnum=0, bus=0, dur=1, startFrame=0, numFrames=512|
    var phase = Line.kr(startFrame, startFrame + numFrames - 1, dur, doneAction: 2);
    Out.kr(bus, BufRd.kr(1, bufnum, phase, interpolation: 2));
}).writeDefFile(infraDir);

// Turns its own channel down while the channel on keyBus sounds. `depth` is
// how far: 0.6 leaves 40 percent. The key reaches full effect at `thresh`
// (a linear amplitude), and below it the ducking is proportional.
SynthDef(\kl_duck, { |inBus=0, outBus=0, keyBus=0, depth=0.8, thresh=0.05,
    attackTime=0.005, releaseTime=0.2, mix=1.0, gain=1.0|
    var dry = In.ar(inBus, 2);
    var key = In.ar(keyBus, 2);
    // Follow the key's peaks at once and slow the ducking down afterwards: a
    // slow follower would settle well below the peak and never reach `depth`.
    // Amplitude.ar and not .kr, which looks at one sample in every block and
    // misses the peaks of a steady tone (measured: 0.03 to 0.1 for a peak
    // of 0.1).
    var env = A2K.kr(Amplitude.ar(max(key[0].abs, key[1].abs), 0.0001, releaseTime.max(0.001)));
    var amount = LagUD.kr((env / thresh.max(0.0001)).clip(0, 1), attackTime.max(0), 0.01);
    var sig = dry * (1 - (depth.clip(0, 1) * amount)) * gain;
    ReplaceOut.ar(outBus, SelectX.ar(mix.clip(0, 1), [dry, sig]));
}).writeDefFile(fxDir);

// A compressor. Both sides are turned down together, so the picture does not
// move. keyBus below 0 means it listens to its own channel.
SynthDef(\kl_comp, { |inBus=0, outBus=0, keyBus=(-1), thresh=0.1, ratio=4.0,
    attackTime=0.005, releaseTime=0.1, makeup=1.0, mix=1.0, gain=1.0|
    var dry = In.ar(inBus, 2);
    var key = In.ar(keyBus.max(0), 2);
    var control = Select.ar(keyBus >= 0, [
        max(dry[0].abs, dry[1].abs), max(key[0].abs, key[1].abs)]);
    var sig = Compander.ar(dry, control, thresh.max(0.0001), 1, ratio.max(1).reciprocal,
        attackTime.max(0.0005), releaseTime.max(0.001)) * makeup * gain;
    ReplaceOut.ar(outBus, SelectX.ar(mix.clip(0, 1), [dry, sig]));
}).writeDefFile(fxDir);

"Mixer synthdefs compiled to: %".format(outputDir).postln;
0.exit;
)
