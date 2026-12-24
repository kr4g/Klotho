"""Every example in docs/mixer.rst runs, as printed, one after another."""
import re
import warnings
from pathlib import Path

import numpy as np
import pytest

from klotho import render as render_files
from klotho.thetos import CompositionalUnit as UC
from tests.desk_render import HAS_NODE, HAS_SCSYNTH, render, stream

GUIDE = (Path(__file__).parent.parent / 'docs' / 'mixer.rst').read_text()


def printed():
    """``[(title, code), ...]`` of every code block, the first one included."""
    title, out = None, []
    lines = GUIDE.splitlines()
    for i, ln in enumerate(lines):
        if i + 1 < len(lines) and re.fullmatch(r'[=~-]{4,}', lines[i + 1]):
            title = ln
        if ln.startswith('.. code-block:: python'):
            body = []
            for x in lines[i + 2:]:
                if x and not x.startswith('   '):
                    break
                body.append(x[3:])
            out.append((title, '\n'.join(body)))
    return out


def blocks():
    """The blocks after the first one, which builds the score."""
    return printed()[1:]


def the_parts():
    """The names the first block takes for granted.

    One bar lasts 2 seconds. The rhythm section and the pad play all three
    bars, the themes one each.
    """
    def unit(inst, n=4, span=1):
        return UC(span=span, tempus='4/4', prolatio=(1,) * n, beat='1/4',
                  bpm=120, inst=inst)
    return dict(
        kick=unit('kl_kicktone', 12, 3), snare=unit('kl_noisebpf', 6, 3),
        hat=unit('kl_noisebpf', 24, 3), bass=unit('kl_saw', 6, 3),
        pad=unit('kl_tri', 1, 3), theme_1=unit('kl_tri'),
        theme_2=unit('kl_tri'), theme_3=unit('kl_tri'))


def opened():
    """The names a reader has after running the first block as printed."""
    names = the_parts()
    exec(printed()[0][1], names)
    return names


def the_score():
    return opened()['score']


def played(score):
    """Play *score*; no block of the guide may be answered with a warning."""
    with warnings.catch_warnings():
        warnings.simplefilter('error')
        result, _ = stream(score)
    assert result['error'] is None and result['warnings'] == []
    if HAS_SCSYNTH:
        audio = render(score)
        assert 0.01 < abs(audio).max() < 2


def test_the_guide_has_its_eight_tasks():
    assert sum(bool(re.match(r'\d\. ', t)) for t, _ in blocks()) == 8


def test_the_opening_puts_the_three_themes_one_after_another():
    s = the_score()
    assert [(s[n].start, s[n].end) for n in ('verse', 'bridge', 'chorus')] == [
        (0.0, 2.0), (2.0, 4.0), (4.0, 6.0)]
    assert s.end == 6.0


@pytest.mark.skipif(not HAS_NODE, reason="needs node")
def test_the_whole_guide_from_the_top():
    names = opened()
    played(names['score'])
    for _, code in blocks():
        exec(code, names)
        played(names['score'])


@pytest.mark.skipif(not HAS_NODE, reason="needs node")
@pytest.mark.parametrize('title,code', blocks())
def test_example_runs(title, code):
    names = opened()
    exec(code, names)
    if "'hall'" in code and 'hall' not in names['score'].tracks:
        # The list of curves further down takes the hall of task 3 as made.
        exec(dict(blocks())['3. Put several parts in one room'], names)
        exec(code, names)
    played(names['score'])


@pytest.mark.skipif(not HAS_NODE, reason="needs node")
def test_each_line_of_the_list_of_curves():
    code = next(c for _, c in blocks() if 'over the whole score' in c)
    lines = re.split(r'\n(?=score\.track)', code)
    assert len(lines) == 8
    for line in lines:
        names = opened()
        exec(dict(blocks())['3. Put several parts in one room'], names)
        exec(line, names)
        played(names['score'])


@pytest.mark.skipif(not HAS_SCSYNTH, reason="needs scsynth")
def test_task_seven_fades_the_pad_in_over_the_bridge():
    """The bridge lasts from 2 to 4 s and the pad from 0 to 6 s: silent
    before the bridge, heard in it, at full level in the chorus."""
    names = opened()
    task = next(c for t, c in blocks() if t.startswith('7. '))
    exec(task.replace("key='kick', depth=0.6", "key='kick', depth=0"), names)
    pad = render_files(names['score'], stems=True)['pad']
    names = opened()
    whole = render_files(names['score'], stems=True)['pad']

    def level(audio, at):
        i = int(at * 48000)
        return np.sqrt((audio[:, i:i + 4800] ** 2).mean())
    assert np.abs(pad[:, :int(1.9 * 48000)]).max() == 0
    # Half way, the level around 3 s is that of the untouched pad times 0.5.
    assert level(pad, 2.95) / level(whole, 2.95) == pytest.approx(0.5, abs=.01)
    assert level(pad, 5.0) / level(whole, 5.0) == pytest.approx(1, abs=.001)
