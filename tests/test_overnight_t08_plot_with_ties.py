"""F14 / RETRO-1: plot() draws a UTS, TemporalBlock or Score whose units hold a tie.

The timeline and score renderers draw one strip rectangle -- one animation step -- per
rhythm-tree LEAF, and the animation converters reserve one step per leaf as well (a tie
continuation gets its own ``__rest__`` step marker). The renderers used to look up each
step's duration in ``unit.durations``, which counts tie GROUPS, so any tie made the walk
run off the end of that tuple and ``plot()`` raised ``IndexError``.

Expected values are hand-derived. Every unit here runs at ``beat='1/4'``, ``bpm=60``, so
one quarter note lasts exactly 1 s:

* ``_tied()`` is 4/4 with proportions ``(1, 2.0, -1)``: the float ``2.0`` ties a half
  note to the opening quarter, then a quarter rest. Leaves last 1 s, 2 s and 1 s; the
  sounding event (one tie group) lasts 3 s.
* ``_plain()`` is 2/4 with proportions ``(1, 1)``: two 1 s leaves.

A step's highlight lasts as long as its own rectangle spans on the time axis, so the
tied continuation pulses for its own 2 s, not for the group's 3 s.
"""
import re
import warnings

import pytest

from klotho.chronos.temporal_units import (
    TemporalUnit as UT,
    TemporalUnitSequence as UTS,
    TemporalBlock as BT,
)
from klotho.thetos import Score, CompositionalUnit as UC


@pytest.fixture(autouse=True)
def _mute_display(monkeypatch):
    import IPython.display
    monkeypatch.setattr(IPython.display, 'display', lambda *a, **k: None)


@pytest.fixture(autouse=True)
def _quiet():
    with warnings.catch_warnings():
        warnings.simplefilter('ignore')
        yield


def _tied(cls=UT):
    return cls(tempus='4/4', prolatio=(1, 2.0, -1), beat='1/4', bpm=60)


def _plain(cls=UT):
    return cls(tempus='2/4', prolatio=(1, 1), beat='1/4', bpm=60)


# Per-leaf real durations of [_tied(), _plain()] laid end to end (hand-derived above).
_UTS_LEAF_SECONDS = [1.0, 2.0, 1.0, 1.0, 1.0]


def _leaf_rect_widths(svg_str):
    """Widths of the leaf rectangles, in step order (``data-idx``)."""
    rects = re.findall(r'<rect id="[^"]+_s(\d+)"[^>]*?width="([0-9.]+)"', svg_str)
    return [float(w) for _, w in sorted(rects, key=lambda r: int(r[0]))]


class TestPublicPlotDoesNotRaise:
    """The row's own repro: the public ``plot()`` on tied containers."""

    def test_row_repro_uts(self):
        from klotho.semeios.visualization import plot
        fig = plot(UTS([UT(tempus='2/4', prolatio=(1, 1.0)),
                        UT(tempus='2/4', prolatio=(1, 1))]))
        assert len(fig._build_static().step_element_ids) == 4

    def test_temporal_block(self):
        from klotho.semeios.visualization import plot
        fig = plot(BT([_tied(), _plain()]))
        assert len(fig._build_static().step_element_ids) == 5

    def test_score_with_tied_unit(self):
        from klotho.semeios.visualization import plot
        score = Score()
        score.append(_tied(UC), name='a')
        fig = plot(score)
        assert len(fig._build_static().step_element_ids) == 3


class TestTimelineStepDurationsArePerLeaf:

    def test_uts_step_durations(self):
        from klotho.semeios.visualization._renderers.svg_timeline import _svg_timeline_ratios
        sd = _svg_timeline_ratios(UTS([_tied(), _plain()]))
        assert sd.step_durations == pytest.approx(_UTS_LEAF_SECONDS)

    def test_block_step_durations(self):
        from klotho.semeios.visualization._renderers.svg_timeline import _svg_timeline_ratios
        sd = _svg_timeline_ratios(BT([_tied(), _plain()]))
        assert sd.step_durations == pytest.approx(_UTS_LEAF_SECONDS)

    def test_compositional_unit_members(self):
        from klotho.semeios.visualization._renderers.svg_timeline import _svg_timeline_ratios
        sd = _svg_timeline_ratios(UTS([_tied(UC), _plain(UC)]))
        assert sd.step_durations == pytest.approx(_UTS_LEAF_SECONDS)

    def test_tied_leaf_drawn_at_its_own_width(self):
        # Rectangle widths follow the leaves 1 s : 2 s : 1 s, then 1 s : 1 s.
        from klotho.semeios.visualization._renderers.svg_timeline import _svg_timeline_ratios
        sd = _svg_timeline_ratios(UTS([_tied(), _plain()]))
        widths = _leaf_rect_widths(sd.svg_str)
        one_second = widths[0]
        assert [w / one_second for w in widths] == pytest.approx(
            [1.0, 2.0, 1.0, 1.0, 1.0], abs=1e-3)


class TestScoreStepDurationsArePerLeaf:

    def test_score_uc_step_durations(self):
        from klotho.semeios.visualization._renderers.svg_score import _svg_score_timeline
        score = Score()
        score.append(_tied(UC), name='a')
        sd = _svg_score_timeline(score)
        assert sd.step_durations == pytest.approx([1.0, 2.0, 1.0])

    def test_score_nested_uts_step_durations(self):
        from klotho.semeios.visualization._renderers.svg_score import _svg_score_timeline
        score = Score()
        score.append(UTS([_tied(), _plain()]), name='a')
        sd = _svg_score_timeline(score)
        assert sd.step_durations == pytest.approx(_UTS_LEAF_SECONDS)


class TestAnimatedStepContractUnderTies:
    """Renderer steps and converter ``_stepIndex`` values must name the same leaves."""

    def test_timeline_animation_triggers_every_leaf_step(self):
        from klotho.semeios.visualization._dispatch.plot_timeline import _plot_timeline
        fig = _plot_timeline(UTS([_tied(), _plain()]), animate=True)
        n_steps = len(fig.svg_data.step_element_ids)
        fired = {ev['_stepIndex'] for ev in fig.audio_payload['events']
                 if ev.get('_stepIndex') is not None}
        # head, tied continuation, rest, then the two plain quarters
        assert (n_steps, fired) == (5, set(range(5)))

    def test_score_animation_triggers_every_leaf_step(self):
        from klotho.semeios.visualization._dispatch.plot_score import _plot_score
        score = Score()
        score.append(_tied(UC), name='a')
        fig = _plot_score(score, animate=True)
        n_steps = len(fig.svg_data.step_element_ids)
        fired = {ev['_stepIndex'] for ev in fig.audio_payload['events']
                 if ev.get('_stepIndex') is not None}
        assert (n_steps, fired) == (3, set(range(3)))
