"""A lattice title cannot execute as script in the ANIMATED 3D lattice output.

Contract criterion F13, docket row RETRO-96. ``AnimatedLattice3dFigure.to_html``
(and the two subclasses that inherit it, ``AnimatedLattice3dSelectFigure`` and
``AnimatedLattice3dShapeFigure``) put the plot title into two places:

* the text of the ``<div id="..._title">`` above the canvas -- an HTML context,
  where ``<`` and ``&`` are what matter;
* a JavaScript string literal, ``var titleText = "...";``, inside the widget's
  ``<script type="module">`` -- a script context, where ``</`` (which ends the
  element), quotes, backslashes and line breaks are what matter.

The old code escaped quotes with a backslash for both, which is right for
neither: markup in a title became live elements, and a ``</script>`` in a title
ended the module script early. The static renderer had the same hole and was
repaired in e78ca23; the animated path was not.

Every expected value below is written out by hand from the escaping rules (HTML:
``<`` -> ``&lt;``, ``>`` -> ``&gt;``; script JSON: a JSON string literal with
``</`` written ``<\\/``), never captured from the code under test. The
assertions say what IS there (the escaped form), not merely that the raw
payload is absent, so a missing file or a quoted correction cannot satisfy them.
"""
import re
import shutil
import subprocess
from html.parser import HTMLParser
from types import SimpleNamespace

import pytest

from klotho.semeios.visualization._animation.animated import (
    AnimatedLattice3dFigure,
    AnimatedLattice3dSelectFigure,
    AnimatedLattice3dShapeFigure,
)

ALL_3D_CLASSES = [
    AnimatedLattice3dFigure,
    AnimatedLattice3dSelectFigure,
    AnimatedLattice3dShapeFigure,
]

# A title that is markup.
INJECT = '<script>alert(1)</script>'
# Hand-derived HTML escaping of INJECT: < -> &lt;, > -> &gt; (no quotes or &).
INJECT_HTML = '&lt;script&gt;alert(1)&lt;/script&gt;'

# A title that tries to close the widget's own <script> element.
BREAKOUT = '</script><script>alert(1)</script>'
# Hand-derived script-safe JSON of BREAKOUT: a double-quoted JSON string with
# every "</" written "<\/" (a no-op once JavaScript parses the string).
BREAKOUT_JS_LINE = 'var titleText = "<\\/script><script>alert(1)<\\/script>";'

# A title a composer could plainly write: an apostrophe and double quotes.
QUOTED = 'Ryan\'s "Tonnetz"'


def _scene(title):
    return SimpleNamespace(
        scene_data={"nodes": [], "axisConfig": {}},
        path_steps=[],
        halo_data={},
        width_px=200, height_px=200,
        title=title,
    )


def _html(cls, title):
    return cls(_scene(title)).to_html()


class _WidgetParser(HTMLParser):
    """Tokenise the widget HTML the way a browser's tokenizer would.

    Records, for the ``..._title`` div, the start tags opened inside it and the
    decoded text it shows; and the raw text of every ``<script type="module">``
    element (a script's content ends at the first ``</script>``, exactly as in
    a browser).
    """

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.title_depth = 0
        self.title_children = []
        self.title_text = []
        self.title_divs_seen = 0
        self.in_module = False
        self.module_scripts = []

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if self.title_depth:
            self.title_children.append(tag)
            if tag == 'div':
                self.title_depth += 1
            return
        if tag == 'div' and (attrs.get('id') or '').endswith('_title'):
            self.title_depth = 1
            self.title_divs_seen += 1
            return
        if tag == 'script' and attrs.get('type') == 'module':
            self.in_module = True
            self.module_scripts.append('')

    def handle_endtag(self, tag):
        if self.title_depth and tag == 'div':
            self.title_depth -= 1
        if tag == 'script' and self.in_module:
            self.in_module = False

    def handle_data(self, data):
        if self.title_depth:
            self.title_text.append(data)
        if self.in_module:
            self.module_scripts[-1] += data


def _parse(html):
    p = _WidgetParser()
    p.feed(html)
    p.close()
    return p


def _widget_module_script(html):
    """The module script that builds the 3D scene (the one naming the canvas)."""
    scripts = [s for s in _parse(html).module_scripts if '_canvas' in s]
    assert len(scripts) == 1, f'expected one scene module script, found {len(scripts)}'
    return scripts[0]


# --- the <div> sink -----------------------------------------------------------

@pytest.mark.parametrize('cls', ALL_3D_CLASSES, ids=lambda c: c.__name__)
def test_markup_title_is_html_escaped_in_title_div(cls):
    """The title div carries the HTML-escaped form of a markup title."""
    html = _html(cls, INJECT)
    assert '>' + INJECT_HTML + '</div>' in html


@pytest.mark.parametrize('cls', ALL_3D_CLASSES, ids=lambda c: c.__name__)
def test_markup_title_opens_no_element_inside_title_div(cls):
    """A browser tokenizer finds no element inside the title div, only text."""
    p = _parse(_html(cls, INJECT))
    assert p.title_divs_seen == 1
    assert p.title_children == []


@pytest.mark.parametrize('cls', ALL_3D_CLASSES, ids=lambda c: c.__name__)
def test_quoted_title_displays_exactly_as_written(cls):
    """The div shows the title's characters exactly: no stray backslashes.

    The old quote escape was JavaScript escaping applied in an HTML context,
    so Ryan's "Tonnetz" displayed as Ryan\\'s \\"Tonnetz\\".
    """
    p = _parse(_html(cls, QUOTED))
    assert ''.join(p.title_text) == QUOTED


# --- the <script> sink --------------------------------------------------------

@pytest.mark.parametrize('cls', ALL_3D_CLASSES, ids=lambda c: c.__name__)
def test_close_tag_title_stays_inside_the_module_script(cls):
    """A ``</script>`` in the title is written ``<\\/script>`` in the JS literal,
    so the module script runs to its own end and still holds the whole line."""
    script = _widget_module_script(_html(cls, BREAKOUT))
    assert BREAKOUT_JS_LINE in script


requires_node = pytest.mark.skipif(shutil.which('node') is None,
                                   reason='node not on PATH')


@requires_node
@pytest.mark.parametrize('cls', ALL_3D_CLASSES, ids=lambda c: c.__name__)
@pytest.mark.parametrize('title', ['ends in a backslash \\', 'two\nlines'],
                         ids=['backslash', 'newline'])
def test_module_script_still_parses_as_javascript(cls, title, tmp_path):
    """A title the JS literal cannot hold raw must not kill the whole widget.

    ``node --check`` is an independent JavaScript parser. A raw backslash
    before the closing quote, or a raw line break, inside ``"..."`` is a
    SyntaxError, and a module script that fails to parse renders nothing.
    """
    script = _widget_module_script(_html(cls, title))
    src = tmp_path / 'widget.mjs'
    src.write_text(script)
    res = subprocess.run(['node', '--check', str(src)],
                         capture_output=True, text=True)
    assert res.returncode == 0, res.stderr


# --- reachability through the public API --------------------------------------

@pytest.fixture
def captured_display(monkeypatch):
    import IPython.display
    shown = []

    def _capture(*objs, **_kw):
        for o in objs:
            shown.append(getattr(o, 'data', o))

    monkeypatch.setattr(IPython.display, 'display', _capture)
    return shown


def _lattice():
    from klotho.tonos.systems.tone_lattices.tone_lattices import ToneLattice
    return ToneLattice(3, resolution=1)


# The ANIMATED 3D widget's ids are klotho_3d_<8 hex>; the static renderer's are
# klotho_3d_static_<8 hex>. .play() can display the static figure too, and the
# static one is already escaped (e78ca23), so the check must look at the
# animated widget alone or it passes on the static figure's text.
_ANIMATED_3D_WRAP = re.compile(r'id="klotho_3d_[0-9a-f]{8}_wrap"')


def _animated_widget_html(captured):
    pages = [s for s in captured
             if isinstance(s, str) and _ANIMATED_3D_WRAP.search(s)]
    assert len(pages) == 1, (
        f'expected exactly one animated 3D lattice widget, found {len(pages)}')
    return pages[0]


def test_public_plot_animate_escapes_title(captured_display):
    """``plot(lattice, animate=True, title=...)`` -- the row's one-line call."""
    from klotho.semeios.visualization.plots import plot
    plot(_lattice(), animate=True, path=[(0, 0, 0), (1, 0, 0)], dur=0.1,
         title=INJECT)
    html = _animated_widget_html(captured_display)
    assert '>' + INJECT_HTML + '</div>' in html


def test_public_plot_play_escapes_title(captured_display):
    """``plot(lattice, title=...).play()`` -- the row's second public path."""
    from klotho.semeios.visualization.plots import plot
    plot(_lattice(), title=INJECT, path=[(0, 0, 0), (1, 0, 0)]).play(dur=0.1)
    html = _animated_widget_html(captured_display)
    assert '>' + INJECT_HTML + '</div>' in html
