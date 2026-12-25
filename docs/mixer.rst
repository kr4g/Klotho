The mixer
=========

A score holds pieces of music, and each piece plays on a named **track**. ``score.track(...)`` says what happens to a
track's sound: its effects, how loud it is, where it stands, and where it goes. Everything you leave out stays neutral.

.. code-block:: python

   from klotho import play
   from klotho.dynatos import Envelope as Env
   from klotho.thetos import Score, SynthDefFX as FX, Parallel, dry, pre, over

   score = Score()
   for part in ('kick', 'snare', 'hat', 'bass', 'pad', 'lead'):
       score.track(part)
   score.add(kick,  track='kick');   score.add(snare, track='snare');   score.add(hat, track='hat')
   score.add(bass,  track='bass');   score.add(pad,   track='pad')
   score.add(theme_1, name='verse',  track='lead')
   score.add(theme_2, name='bridge', track='lead', after='verse')
   score.add(theme_3, name='chorus', track='lead', after='bridge')

``score.add`` wants a track that exists, hence the loop at the top. ``after='verse'`` puts the bridge where the verse
ends; ``score.append`` would wait for the end of the whole score, and here the drums play on underneath.

Set the tracks whenever you like. Calling ``score.track`` again changes only the arguments you name, and each one you
name replaces its old value. You can edit a cell and run it again.

Eight things to do
------------------

1. Make one part quieter
~~~~~~~~~~~~~~~~~~~~~~~~

.. code-block:: python

   score.track('pad', gain=0.5)

``gain=1`` is the level as played and ``0.5`` is half of it (6 dB less). If you think in decibels, write
``gain=decibel(-6)`` with ``from klotho.thetos import decibel``; sends, branches, the points of an ``Env`` and the
levels among an effect's settings take it too. ``mute=True`` silences a track, and
``play(score, solo='pad')`` plays it alone, with its reverb.

2. Place parts left and right
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

.. code-block:: python

   score.track('hat', pan=-0.4)
   score.track('snare', pan=0.4)

``pan`` goes from -1 (left) to 1 (right). ``width`` is the stereo width: 1 as it is, 0 mono, up to 2 wider. Width is
applied first, so ``width=0.3, pan=0.5`` is a narrow picture standing half right.

3. Put several parts in one room
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

.. code-block:: python

   score.track('hall', inserts=[FX('kl_reverb', mix=1, room=0.8)])
   score.track('pad',   sends={'hall': 0.5})
   score.track('lead',  sends={'hall': 0.2})
   score.track('snare', sends={'hall': 0.1})

``hall`` is a track like any other, without notes of its own. The others **send** it a copy; their own sound still goes
out directly. Keep the shared effect at ``mix=1``, because the untouched sound is there already.

4. Hear only the reverb of a part
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

.. code-block:: python

   score.track('hall', inserts=[FX('kl_reverb', mix=1)])
   score.track('lead', gain=0, sends={'hall': pre(1)})

A send normally follows the track's gain and pan. ``pre(...)`` takes the copy before them, so it is still there when the
track itself is turned down.

5. Treat several parts as one
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

.. code-block:: python

   score.track('drums', inserts=[FX('kl_distortion', dist=0.3)], gain=0.7)
   for part in ('kick', 'snare', 'hat'):
       score.track(part, out='drums')

``out`` names the track a track goes into. The finished mix is a track too: ``score.track('main', gain=0.9)``.

6. Slip a treated copy underneath
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

.. code-block:: python

   score.track('bass', inserts=[Parallel([dry, (0.3, FX('kl_bitcrush', bits=4))])])

``Parallel`` stands anywhere among the inserts. It copies the sound into **branches** and adds them up again. A branch is
``dry`` (the untouched sound), an effect, or a list of effects in order; ``(0.3, branch)`` gives it a level. For a
crossfade from the untouched sound to a chain, write ``Parallel([effect, effect], mix=0.3)``.

7. Make room for the kick, and fade something in
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

.. code-block:: python

   score.track('pad', inserts=[FX('kl_duck', key='kick', depth=0.6)],
                      gain=over(Env([0, 1]), 'bridge'))

``kl_duck`` turns its track down whenever the track named by ``key`` sounds; ``depth`` is how far, and 1 is silence. It
hears that track before its gain, so ``gain=0`` on the kick makes a silent trigger (``mute=True`` stops the ducking
too). Solo leaves it working. ``kl_comp``, a compressor, takes a ``key`` as well.

**Every number can be a curve.** ``over(curve, 'bridge')`` lays a curve over the item of that name; it moves along when
the item moves.

8. All of it together
~~~~~~~~~~~~~~~~~~~~~

.. code-block:: python

   for part in ('kick', 'snare', 'hat'):
       score.track(part, out='drums')
   score.track('drums', inserts=[Parallel([dry, (0.4, [FX('kl_comp', thresh=0.05), FX('kl_distortion')])])])
   score.track('room',  inserts=[FX('kl_reverb', mix=1), FX('kl_duck', key='kick')])
   score.track('snare', sends={'room': 0.3})
   score.track('lead',  sends={'room': 0.25},
                        pan=over(Env([-1, 1, 0]), 'verse', 'chorus'))

The drums go out untouched with a compressed, distorted copy beneath. The snare and the lead share a room that makes way
for the kick. The lead wanders from left to right to the middle in one curve, from the start of the verse to the end of
the chorus.

Curves
------

Wherever a number goes, these go too:

.. code-block:: python

   score.track('pad', gain=Env([0, 1, 0]))                             # over the whole score
   score.track('pad', gain=over(Env([0, 1]), 'verse', 'chorus'))       # start of one item to end of another
   score.track('pad', gain=over(Env([0, 1]), 4, 12))                   # seconds
   score.track('pad', pan=lambda t: 0.5 * (-1) ** int(t))              # a function of seconds
   score.track('pad', gain=[0.8, over(Env([0.8, 0.2]), 'bridge'),      # a resting value, then curves in turn
                                 over(Env([0.2, 1]), 'chorus')])
   score.track('pad', sends={'hall': over(Env([0, 0.6]), 'chorus')})
   score.track('pad', inserts=[FX('kl_lpf', freq=Env([300, 6000], warp='exp'))])
   score.track('pad', inserts=[Parallel([dry, (Env([0, 0.5]), FX('kl_bitcrush'))])])

An ``Envelope`` is stretched to fit. A list works everywhere a curve does. Before its first curve a setting has the plain
number that starts the list, or else the value the curve begins with: a fade-in waits in silence. After a curve, and
between two, it stays where the last one ended. Two curves on one setting may follow each
other but not overlap.

``notes`` lays a curve over a setting of the **instruments**, across as many units as you like:

.. code-block:: python

   score.track('lead', notes={'toneLPFRatio': over(Env([1, 6]), 'verse', 'chorus')})

It takes hold of every note held in that stretch, in place of the note's own value (not of a gong still ringing after
its written length). The instruments may differ if
all of them have the setting. For loudness, a curve on ``gain`` is usually better: it leaves the accents in the notes
alone.

Effects and their settings
--------------------------

Every effect also has ``mix`` (0 untouched, 1 only the effect) and ``gain``.

=================  =========================================================================
``kl_reverb``      ``room`` 0 to 1 (size), ``damp`` 0 to 1 (how dull)
``chip_echo``      ``delayTime`` up to 1 s, ``decayTime`` in seconds, ``tone`` in Hz
``kl_lpf``         ``freq`` in Hz, ``rq`` (smaller rings more); keeps what is below ``freq``
``kl_hpf``         ``freq`` in Hz, ``rq``; keeps what is above ``freq``
``kl_comp``        ``thresh`` (a level, 0.1 is -20 dB), ``ratio``, ``attackTime``, ``releaseTime``,
                   ``makeup`` (level afterwards), ``key``
``kl_duck``        ``key``, ``depth`` 0 to 1, ``thresh``, ``attackTime``, ``releaseTime``
``kl_distortion``  ``dist`` 0 to 1
``kl_bitcrush``    ``bits`` (fewer is rougher), ``crush`` (more is rougher)
``kl_tremolo``     ``rate`` per second, ``depth`` 0 to 1
``lofi_tape``      ``drive``, ``wowDepth``, ``flutterDepth``, ``highCut`` in Hz, ``hiss``
=================  =========================================================================

Good to know
------------

* **Order.** Declare tracks in any order; one may name another that comes later. A name that does not exist, or a loop
  (``a`` feeds ``b`` feeds ``a``), is refused when you play, with the loop written out.
* **Slips.** ``score.track('leed', gain=0.5)`` makes a new track. When you play, a warning names every track that has no
  notes and that nothing goes into. An effect or a setting Klotho does not know gets a warning where you write it.
* **Where the sound goes.** Notes and incoming sound, then inserts, ``pre`` sends, ``gain``, ``width``, ``pan``, other
  sends, ``out``. ``mute`` silences the track and all its sends.
* **Two ways to pan.** ``score.track('lead', pan=-1, pan_law='power')``. The normal law, ``'balance'``, turns the far
  side down; a mono sound gets softer as it moves out, and nothing ever gets louder. ``'power'`` keeps a mono sound
  equally loud wherever it stands: at the side one loudspeaker does the work of two, so it gets 3 dB more. A note's own
  ``pan`` is separate and comes first.
* **Levels add up.** Two equal branches or tracks are 6 dB louder than one. Nothing is evened out for you.
* **Echoes on a shared track.** ``score.track('echo', inserts=[FX('chip_echo', mix=1, delayTime=0.375, decayTime=2)])``.
  ``kl_delay`` and ``fd_combDelay`` always let the untouched sound through as well.
* **Changing a list.** ``inserts=[...]`` and ``sends={...}`` are the whole list each time. To add an effect, write the
  chain again with the new one in it; ``inserts=[]`` and ``sends={}`` empty it.
* **Tails.** After the last note the mixer stays up for five seconds. A longer reverb needs
  ``play(score, ring_time=12)``.
* **Stems.** ``play(score, record=True)`` can record one file for each track that goes to ``main``, shared effects and
  groups included. Added together they are what enters ``main``.
  In the browser's stems, notes on no track of their own are only in the mix.
* **Files without the browser.** ``render(score, 'piece.wav', stems=True)`` (``from klotho import render``) writes the mix
  and the stems in one go. It needs SuperCollider on the computer.
* **Speaker arrays.** A track declared with ``speakers=`` does not take these settings yet.
* **The SuperCollider player.** ``Score.write`` stores all of this in the file, but the ``Klotho-SC`` player does not
  read the mixer settings: gains, pans, mutes, sends, groups and their curves are left out, and a track with ``Parallel``
  is silent there. ``Score.write`` warns and names the tracks. For the whole mix, use ``render``.
* **Your own effects.** Any stereo effect SynthDef with ``inBus`` and ``outBus`` works. Give it a ``keyBus`` control and
  it can listen to another track through ``key=``.
