"""Every example in docs/mixer.rst runs, as written, on a real score."""
import re
from pathlib import Path

import pytest

from klotho.dynatos import Envelope as Env
from klotho.thetos import (
    CompositionalUnit as UC, Parallel, Score, SynthDefFX as FX, dry, over, pre,
)
from tests.desk_render import HAS_NODE, HAS_SCSYNTH, render, stream

GUIDE = (Path(__file__).parent.parent / 'docs' / 'mixer.rst').read_text()


def blocks():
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
    return out[1:]              # the first one builds the score


def the_score():
    def unit(inst, n=4):
        return UC(tempus='4/4', prolatio=(1,) * n, beat='1/4', bpm=120,
                  inst=inst)
    s = Score()
    for t in ('kick', 'snare', 'hat', 'bass', 'pad', 'lead'):
        s.track(t)
    s.add(unit('kl_kicktone'), track='kick')
    s.add(unit('kl_noisebpf', 2), track='snare')
    s.add(unit('kl_noisebpf', 8), track='hat')
    s.add(unit('kl_saw', 2), track='bass')
    s.add(unit('kl_tri', 1), track='pad')
    for name in ('verse', 'bridge', 'chorus'):
        s.add(unit('kl_tri'), name=name, track='lead',
              at={'verse': 0.0, 'bridge': 2.0, 'chorus': 4.0}[name])
    return s


def test_the_guide_has_its_eight_tasks():
    assert [t[0] for t, _ in blocks()][:8] == list('12345678')


@pytest.mark.skipif(not HAS_NODE, reason="needs node")
@pytest.mark.parametrize('title,code', blocks(), ids=lambda x: x[:20])
def test_example_runs(title, code):
    lines = [code]
    if title == 'Curves' and 'whole score' in code:
        # Alternatives, one per statement.
        lines = re.split(r'\n(?=score\.track)', code)
        assert len(lines) == 8
    for snippet in lines:
        score = the_score()
        score.track('hall')
        exec(snippet, dict(score=score, Env=Env, FX=FX, Parallel=Parallel,
                           dry=dry, pre=pre, over=over))
        result, _ = stream(score)
        assert result['error'] is None and result['warnings'] == []
        if HAS_SCSYNTH:
            audio = render(score)
            assert 0.01 < abs(audio).max() < 2
