(
var outputDir = thisProcess.nowExecutingPath.dirname +/+ "synthdefs";
var instDir = outputDir +/+ "instruments";
var fxDir = outputDir +/+ "effects";
var infraDir = outputDir +/+ "infra";
outputDir.mkdir;
instDir.mkdir;
fxDir.mkdir;
infraDir.mkdir;

SynthDef(\kl_tri, { |out=0, freq=440, amp=0.5, gate=1, pan=0, portamento=0.1,
    vibRate=5, vibDepth=0, toneLPFRatio=2, filterEnvAmt=0.2, softDrive=1.1, softMix=0.08,
    attackTime=0.05, decayTime=0.08, sustainLevel=0.75, releaseTime=0.25, peakLevel=1.0,
    attackCurve=(-4), decayCurve=(-2), releaseCurve=(-4)|
    var sig, env, f, vib, cutoff;
    f = VarLag.kr(freq.max(0.001), portamento.max(0.0), warp: \exp);
    vib = SinOsc.kr(vibRate.max(0.01), mul: vibDepth).midiratio;
    f = f * vib;
    env = EnvGen.kr(
        Env([0, peakLevel, sustainLevel * peakLevel, 0], [attackTime, decayTime, releaseTime], [attackCurve, decayCurve, releaseCurve], 2),
        gate,
        doneAction: 2
    );
    cutoff = (f * toneLPFRatio.max(0.25) * (1 + (filterEnvAmt.clip(0.0, 2.0) * env))).clip(40, (f * 8).min(12000));
    sig = LFTri.ar(f);
    sig = LPF.ar(sig, cutoff);
    sig = XFade2.ar(sig, tanh(sig * softDrive.max(0.1)), (softMix.clip(0.0, 1.0) * 2) - 1);
    sig = sig * env * amp;
    sig = Pan2.ar(sig, pan);
    Out.ar(out, sig);
}).writeDefFile(instDir);

SynthDef(\kl_sine, { |out=0, freq=440, amp=0.3, gate=1, pan=0, portamento=0.1,
    vibRate=5, vibDepth=0,
    attackTime=0.05, decayTime=0.15, sustainLevel=0.8, releaseTime=0.8, peakLevel=1.0,
    attackCurve=(-4), decayCurve=(-2), releaseCurve=(-4)|
    var sig, env, f, vib;
    f = VarLag.kr(freq.max(0.001), portamento.max(0.0), warp: \exp);
    vib = SinOsc.kr(vibRate.max(0.01), mul: vibDepth).midiratio;
    f = f * vib;
    env = EnvGen.kr(
        Env([0, peakLevel, sustainLevel * peakLevel, 0], [attackTime, decayTime, releaseTime], [attackCurve, decayCurve, releaseCurve], 2),
        gate,
        doneAction: 2
    );
    sig = SinOsc.ar(f);
    sig = sig * env * amp;
    sig = Pan2.ar(sig, pan);
    Out.ar(out, sig);
}).writeDefFile(instDir);

SynthDef(\kl_sqr, { |out=0, freq=440, amp=0.4, gate=1, pan=0, width=0.5, portamento=0.1,
    vibRate=5, vibDepth=0, toneLPFRatio=2, filterEnvAmt=0.2, softDrive=1.1, softMix=0.08,
    attackTime=0.05, decayTime=0.07, sustainLevel=0.65, releaseTime=0.2, peakLevel=1.0,
    attackCurve=(-3), decayCurve=(-2), releaseCurve=(-4)|
    var sig, env, f, vib, cutoff;
    f = VarLag.kr(freq.max(0.001), portamento.max(0.0), warp: \exp);
    vib = SinOsc.kr(vibRate.max(0.01), mul: vibDepth).midiratio;
    f = f * vib;
    env = EnvGen.kr(
        Env([0, peakLevel, sustainLevel * peakLevel, 0], [attackTime, decayTime, releaseTime], [attackCurve, decayCurve, releaseCurve], 2),
        gate,
        doneAction: 2
    );
    cutoff = (f * toneLPFRatio.max(0.25) * (1 + (filterEnvAmt.clip(0.0, 2.0) * env))).clip(40, (f * 8).min(12000));
    sig = Pulse.ar(f, width.clip(0.01, 0.99));
    sig = LPF.ar(sig, cutoff);
    sig = XFade2.ar(sig, tanh(sig * softDrive.max(0.1)), (softMix.clip(0.0, 1.0) * 2) - 1);
    sig = sig * env * amp;
    sig = LeakDC.ar(sig);
    sig = Pan2.ar(sig, pan);
    Out.ar(out, sig);
}).writeDefFile(instDir);

SynthDef(\kl_saw, { |out=0, freq=440, amp=0.35, gate=1, pan=0, portamento=0.1,
    vibRate=5, vibDepth=0, toneLPFRatio=2, filterEnvAmt=0.2, softDrive=1.1, softMix=0.08,
    attackTime=0.05, decayTime=0.1, sustainLevel=0.7, releaseTime=0.25, peakLevel=1.0,
    attackCurve=(-4), decayCurve=(-2), releaseCurve=(-4)|
    var sig, env, f, vib, cutoff;
    f = VarLag.kr(freq.max(0.001), portamento.max(0.0), warp: \exp);
    vib = SinOsc.kr(vibRate.max(0.01), mul: vibDepth).midiratio;
    f = f * vib;
    env = EnvGen.kr(
        Env([0, peakLevel, sustainLevel * peakLevel, 0], [attackTime, decayTime, releaseTime], [attackCurve, decayCurve, releaseCurve], 2),
        gate,
        doneAction: 2
    );
    cutoff = (f * toneLPFRatio.max(0.25) * (1 + (filterEnvAmt.clip(0.0, 2.0) * env))).clip(40, (f * 8).min(12000));
    sig = Saw.ar(f);
    sig = LPF.ar(sig, cutoff);
    sig = XFade2.ar(sig, tanh(sig * softDrive.max(0.1)), (softMix.clip(0.0, 1.0) * 2) - 1);
    sig = sig * env * amp;
    sig = Pan2.ar(sig, pan);
    Out.ar(out, sig);
}).writeDefFile(instDir);

SynthDef(\kl_noisebpf, { |out=0, freq=440, amp=0.2, gate=1, pan=0, portamento=0.1,
    rq=0.001,
    attackTime=0.05, decayTime=0.12, sustainLevel=0.85, releaseTime=0.35, peakLevel=1.0,
    attackCurve=(-4), decayCurve=(-2), releaseCurve=(-4)|
    var sig, env, f, rqClip, bpfMul;
    f = VarLag.kr(freq.max(0.001), portamento.max(0.0), warp: \exp);
    rqClip = rq.clip(0.001, 1.0);
    env = EnvGen.kr(
        Env([0, peakLevel, sustainLevel * peakLevel, 0], [attackTime, decayTime, releaseTime], [attackCurve, decayCurve, releaseCurve], 2),
        gate,
        doneAction: 2
    );
    bpfMul = rqClip.linexp(0.001, 1.0, 16.0, 0.5);
    sig = BPF.ar(WhiteNoise.ar(1), f.clip(40, 18000), rqClip, bpfMul);
    sig = sig * env * amp;
    sig = Pan2.ar(sig, pan);
    Out.ar(out, sig);
}).writeDefFile(instDir);

SynthDef(\kl_kicktone, { |out=0, amp=0.85, pan=0,
    dur=0.6, baseFreq=110, pitchDrop=2.0, pitchDropTime=0.04, pitchCurve=(-6),
    clickAmp=0.004, clickHPF=1800, clickLPF=6500, clickAtk=0.001, clickDec=0.01, clickCurve=(-2),
    bodyAtk=0.001, bodyDec=0.16, bodyCurve=(-5),
    sustainAtk=0.004, sustainRel=0.1, sustainCurve=(-3), sustainMix=0.45,
    sustainLPF=1800, drive=1.03|
    var clickEnv, bodyEnv, sustainEnv, pitchEnv;
    var click, body, sustain, sig, sustainHold;
    sustainHold = (dur - sustainAtk - sustainRel).max(0.01);
    pitchEnv = EnvGen.kr(Env([pitchDrop, 1], [pitchDropTime], [pitchCurve]));
    clickEnv = EnvGen.kr(Env.perc(clickAtk, clickDec, curve: clickCurve));
    bodyEnv = EnvGen.kr(Env.perc(bodyAtk, bodyDec.min(dur), curve: bodyCurve));
    sustainEnv = EnvGen.kr(Env([0, 1, 1, 0], [sustainAtk, sustainHold, sustainRel], [sustainCurve, 0, sustainCurve]), doneAction: 2);
    click = LPF.ar(HPF.ar(WhiteNoise.ar(1), clickHPF.max(80)), clickLPF.max(200)) * clickEnv * clickAmp;
    body = SinOsc.ar(baseFreq.max(20) * pitchEnv) * bodyEnv;
    sustain = SinOsc.ar(baseFreq.max(20)) * sustainEnv * sustainMix;
    sustain = LPF.ar(sustain, sustainLPF.max(80));
    sig = (body + sustain + click) * amp;
    sig = tanh(sig * drive.max(0.1));
    sig = Pan2.ar(sig, pan);
    Out.ar(out, sig);
}).writeDefFile(instDir);

SynthDef(\__busRouter, { |inBus=0, outBus=0, gain=1.0|
    var sig = In.ar(inBus, 2);
    sig = sig * gain;
    ReplaceOut.ar(inBus, sig);
    Out.ar(outBus, sig);
}).writeDefFile(infraDir);

SynthDef(\__busRouterMonitor, { |inBus=0, outBus=0, gain=1.0, id=0|
    var amp, peak;
    var sig = In.ar(inBus, 2);
    sig = sig * gain;
    amp = Amplitude.kr(sig, 0.01, 0.1);
    peak = amp.sum * 0.5;
    SendReply.kr(Impulse.kr(20), '/trackLevel', [peak, id]);
    ReplaceOut.ar(inBus, sig);
    Out.ar(outBus, sig);
}).writeDefFile(infraDir);

SynthDef(\__chainLimiter, { |inBus=0, outBus=0, gain=1.0, preGain=1.0, limitLevel=0.95, lookAhead=0.01|
    var sig = In.ar(inBus, 2);
    sig = sig * preGain.max(0.0);
    sig = Limiter.ar(sig, limitLevel.clip(0.01, 1.0), lookAhead.max(0.001));
    sig = sig * gain.max(0.0);
    sig = LeakDC.ar(sig);
    ReplaceOut.ar(inBus, sig);
    Out.ar(outBus, sig);
}).writeDefFile(infraDir);

SynthDef(\__klEnvCtrl, { |bufnum=0, bus=0, dur=1, startFrame=0, numFrames=512|
    var phase = Line.kr(startFrame, startFrame + numFrames - 1, dur, doneAction: 2);
    // Sample-and-hold the bus in ~30ms steps instead of writing every control
    // block: instrument params glide through VarLag(warp:\exp) / the FoxDot
    // idiom, which expand to a Changed()-retriggered EnvGen — against a bus
    // that moves EVERY block the trigger never re-arms, and mapped params
    // freeze at their onset value (freq envelopes played as a static cluster
    // while chase-free params like amp followed theirs). Discrete steps pulse
    // Changed() once per step; the synth's own portamento smooths the glide.
    // Past 15.36 s (512 frames at 30 ms) a step is less than one frame, and
    // BufRd reads between the frames. Rounding the step up to a whole frame
    // made a five-minute envelope move only every 0.6 s.
    var stepFrames = (numFrames / dur) * 0.03;
    var stepped = startFrame + (((phase - startFrame) / stepFrames).floor * stepFrames);
    Out.kr(bus, BufRd.kr(1, bufnum, stepped, interpolation: 2));
}).writeDefFile(infraDir);

SynthDef(\kl_reverb, { |inBus=0, outBus=0, mix=0.3, room=0.7, damp=0.5, gain=1.0|
    var sig = In.ar(inBus, 2);
    sig = FreeVerb.ar(sig, mix.clip(0, 1), room.clip(0, 1), damp.clip(0, 1));
    sig = sig * gain;
    ReplaceOut.ar(outBus, sig);
}).writeDefFile(fxDir);

SynthDef(\kl_delay, { |inBus=0, outBus=0, delayTime=0.25, decayTime=1.0, maxDelay=2.0, mix=1.0, gain=1.0|
    var dry = In.ar(inBus, 2);
    var sig = dry;
    sig = sig + CombL.ar(sig, maxDelay.max(delayTime), delayTime.max(0.001), decayTime);
    sig = sig * gain;
    sig = SelectX.ar(mix.clip(0, 1), [dry, sig]);
    ReplaceOut.ar(outBus, sig);
}).writeDefFile(fxDir);

SynthDef(\kl_distortion, { |inBus=0, outBus=0, dist=0.5, mix=1.0, gain=1.0|
    var sig, dry;
    sig = In.ar(inBus, 2);
    dry = sig;
    sig = CrossoverDistortion.ar(sig, amp: 0.2, smooth: 0.01);
    sig = sig + (0.1 * dist * DynKlank.ar(
        `[[60, 61, 240, 3000 + SinOsc.ar(62, mul: 100)], nil, [0.1, 0.1, 0.05, 0.01]], sig));
    sig = (sig.cubed * 8).softclip * 0.5;
    sig = SelectX.ar(dist.clip(0, 1), [dry, sig]);
    sig = sig * gain;
    sig = SelectX.ar(mix.clip(0, 1), [dry, sig]);
    ReplaceOut.ar(outBus, sig);
}).writeDefFile(fxDir);

SynthDef(\kl_bitcrush, { |inBus=0, outBus=0, bits=8, crush=4, mix=1.0, gain=1.0|
    var dry = In.ar(inBus, 2);
    var sig = dry;
    sig = Decimator.ar(sig, rate: (44100 / crush.max(1)).max(100), bits: bits.clip(1, 24));
    sig = sig * gain;
    sig = SelectX.ar(mix.clip(0, 1), [dry, sig]);
    ReplaceOut.ar(outBus, sig);
}).writeDefFile(fxDir);

SynthDef(\kl_lpf, { |inBus=0, outBus=0, freq=1200, rq=1.0, mix=1.0, gain=1.0|
    var dry = In.ar(inBus, 2);
    var sig = dry;
    sig = RLPF.ar(sig, freq.clip(20, 20000), rq.clip(0.01, 2));
    sig = sig * gain;
    sig = SelectX.ar(mix.clip(0, 1), [dry, sig]);
    ReplaceOut.ar(outBus, sig);
}).writeDefFile(fxDir);

SynthDef(\kl_hpf, { |inBus=0, outBus=0, freq=200, rq=1.0, mix=1.0, gain=1.0|
    var dry = In.ar(inBus, 2);
    var sig = dry;
    sig = RHPF.ar(sig, freq.clip(20, 20000), rq.clip(0.01, 2));
    sig = sig * gain;
    sig = SelectX.ar(mix.clip(0, 1), [dry, sig]);
    ReplaceOut.ar(outBus, sig);
}).writeDefFile(fxDir);

SynthDef(\kl_tremolo, { |inBus=0, outBus=0, rate=4.0, depth=0.5, mix=1.0, gain=1.0|
    var dry = In.ar(inBus, 2);
    var sig = dry;
    var mod = SinOsc.kr(rate.max(0.01), mul: depth.clip(0, 1) * 0.5, add: 1 - (depth.clip(0, 1) * 0.5));
    sig = sig * mod;
    sig = sig * gain;
    sig = SelectX.ar(mix.clip(0, 1), [dry, sig]);
    ReplaceOut.ar(outBus, sig);
}).writeDefFile(fxDir);

SynthDef(\kl_chop, { |inBus=0, outBus=0, rate=4.0, mix=1.0, gain=1.0|
    var dry = In.ar(inBus, 2);
    var sig = dry;
    sig = sig * LFPulse.kr(rate.max(0.01), add: 0.01);
    sig = sig * gain;
    sig = SelectX.ar(mix.clip(0, 1), [dry, sig]);
    ReplaceOut.ar(outBus, sig);
}).writeDefFile(fxDir);

// One-shot sample players (mono / stereo buffers). Non-gated, kicktone-style
// lifecycle: a fixed AR-around-hold envelope self-frees at `duration`.
// duration <= 0 means "play the remaining sample once in full".
// rate follows PlayBuf semantics (1 normal, -1 backward, |r|<1 slower);
// pos is the 0-1 relative start position within the buffer.
SynthDef(\kl_sampler1, { |out=0, buf=0, amp=0.5, pan=0, rate=1, pos=0, loop=0,
    duration=0, attackTime=0.001, releaseTime=0.05,
    attackCurve=(-4), releaseCurve=(-4)|
    var sig, env, effDur, hold, remaining, player;
    remaining = (BufDur.kr(buf) * (1 - pos.clip(0, 1))) / rate.abs.max(0.001);
    effDur = Select.kr(duration <= 0, [duration, remaining + releaseTime]);
    hold = (effDur - attackTime - releaseTime).max(0.01);
    env = EnvGen.kr(
        Env([0, 1, 1, 0], [attackTime, hold, releaseTime], [attackCurve, 0, releaseCurve]),
        doneAction: 2
    );
    player = PlayBuf.ar(1, buf, rate * BufRateScale.kr(buf),
        startPos: pos.clip(0, 1) * BufFrames.kr(buf), loop: loop);
    FreeSelf.kr(Done.kr(player) * (loop <= 0));
    sig = player * env * amp;
    sig = Pan2.ar(sig, pan);
    Out.ar(out, sig);
}).writeDefFile(instDir);

SynthDef(\kl_sampler2, { |out=0, buf=0, amp=0.5, pan=0, rate=1, pos=0, loop=0,
    duration=0, attackTime=0.001, releaseTime=0.05,
    attackCurve=(-4), releaseCurve=(-4)|
    var sig, env, effDur, hold, remaining, player;
    remaining = (BufDur.kr(buf) * (1 - pos.clip(0, 1))) / rate.abs.max(0.001);
    effDur = Select.kr(duration <= 0, [duration, remaining + releaseTime]);
    hold = (effDur - attackTime - releaseTime).max(0.01);
    env = EnvGen.kr(
        Env([0, 1, 1, 0], [attackTime, hold, releaseTime], [attackCurve, 0, releaseCurve]),
        doneAction: 2
    );
    player = PlayBuf.ar(2, buf, rate * BufRateScale.kr(buf),
        startPos: pos.clip(0, 1) * BufFrames.kr(buf), loop: loop);
    FreeSelf.kr(Done.kr(player) * (loop <= 0));
    sig = Balance2.ar(player[0], player[1], pan) * env * amp;
    Out.ar(out, sig);
}).writeDefFile(instDir);

"All synthdefs compiled to: %".format(outputDir).postln;
)
