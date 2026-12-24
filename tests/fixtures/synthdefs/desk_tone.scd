(
// A steady two-channel source for tests/test_mixer_*.py: a sine on the left
// at ampL and the same sine on the right at ampR, switched on and off by its
// gate without fades. kgain and kgain2 exist in one def each, for curves that
// cross from one instrument to another.
var dir = thisProcess.nowExecutingPath.dirname;
SynthDef(\desk_tone, { |out=0, gate=1, freq=1000, ampL=0.1, ampR=0.1, level=1|
    FreeSelf.kr(gate <= 0);
    Out.ar(out, SinOsc.ar(freq) * [ampL, ampR] * level);
}).writeDefFile(dir);
SynthDef(\desk_tone2, { |out=0, gate=1, freq=1000, ampL=0.1, ampR=0.1, level=1, other=0|
    FreeSelf.kr(gate <= 0);
    Out.ar(out, SinOsc.ar(freq) * [ampL, ampR] * level);
}).writeDefFile(dir);
SynthDef(\desk_tone_plain, { |out=0, gate=1, freq=1000, ampL=0.1, ampR=0.1|
    FreeSelf.kr(gate <= 0);
    Out.ar(out, SinOsc.ar(freq) * [ampL, ampR]);
}).writeDefFile(dir);
// One click, and an effect pair with a known sum: halve, and flip.
SynthDef(\desk_click, { |out=0, amp=0.5, dur=0.1|
    Line.kr(0, 1, dur, doneAction: 2);
    Out.ar(out, Impulse.ar(0) * amp ! 2);
}).writeDefFile(dir);
SynthDef(\desk_scale, { |inBus=0, outBus=0, by=0.5|
    ReplaceOut.ar(outBus, In.ar(inBus, 2) * by);
}).writeDefFile(dir);
0.exit;
)
