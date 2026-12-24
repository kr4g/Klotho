"""A seeded piece is the same piece in the next session.

Docket: PARAM-1 (which field got which draw depended on the process), CAND-70
(so did the order of the fields a score writes).
"""

import os
import subprocess
import sys

CODE = '''
import contextlib, io, json, random, tempfile
from klotho.thetos import CompositionalUnit as UC, Score
from klotho.thetos.parameters.bind import Bind
random.seed(1)
uc = UC(tempus='4/4', prolatio=(1, 1),
        pfields={k: Bind(random.random) for k in ('amp', 'pan', 'freq', 'cutoff')},
        mfields={k: Bind(random.random) for k in ('seat', 'row', 'bow')})
print([(list(e.pfields.items()), list(e.mfields.items())) for e in uc])
print(list(uc.leaves[0].pfields.items()))
score = Score()
score.add(UC(tempus='4/4', prolatio=(1, 1), pfields={'pan': .1, 'amp': .2, 'freq': 440., 'cutoff': 9.}))
with tempfile.NamedTemporaryFile(suffix='.json') as f:
    with contextlib.redirect_stdout(io.StringIO()):
        score.write(f.name)
    print([list(e.get('pfields', {})) for e in json.load(open(f.name)).get('events', [])])
'''


def test_a_seeded_unit_and_a_written_score_do_not_depend_on_the_process():
    runs = {subprocess.run([sys.executable, '-W', 'ignore', '-c', CODE], check=True, text=True,
                           capture_output=True, env={**os.environ, 'PYTHONHASHSEED': str(h)}).stdout
            for h in range(4)}
    assert len(runs) == 1
    assert "'amp'" in runs.pop()
