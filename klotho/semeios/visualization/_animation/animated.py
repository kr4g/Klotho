import uuid

from .._shared.svg_shared import _script_json
from .._cdn import (
    cdn_scripts,
    THREEJS_CDN, THREEJS_ORBIT_CDN, THREEJS_TRACKBALL_CDN,
)

from .base import (
    build_session_preamble, build_control_bar_html,
    build_nav_controls_html, build_scripts_html, build_playback_js,
    build_shape_playback_js, build_recorder_js,
)
from .._renderers.threejs_lattice import (
    THREEJS_CLICK_PREVIEW_JS, THREEJS_SHAPE_EDGES_JS, THREEJS_NODE_MESHES_JS,
)


def _extract_needed_synthdefs(audio_payload, record=False):
    """SynthDef names an animated payload's page must be sent.

    ``record=True`` adds the per-stem decoders a binaural pass needs
    (:func:`~klotho.utils.playback.supersonic.engine.needed_stem_decoders`),
    exactly as ``SuperSonicEngine`` does.

    Shape adapter only: an animation payload is either a bare event list
    or a dict carrying ``events`` plus (for a Score) ``meta`` and
    ``controlData``.  The name collection itself is
    :func:`klotho.utils.playback.supersonic.engine.needed_synthdefs`, the
    same function ``SuperSonicEngine`` uses, so the animated page and the
    standalone widget cannot ship different sets.  They did: this
    function once walked event ``defName`` s alone, and dropped every
    insert FX and every spatial width def, silently, all the way to
    silence in the browser.
    """
    from klotho.utils.playback.supersonic.engine import (
        needed_stem_decoders, needed_synthdefs,
    )

    if not audio_payload:
        return None
    if isinstance(audio_payload, list):
        events, meta, control_data = audio_payload, None, None
    else:
        events = audio_payload.get("events", [])
        meta = audio_payload.get("meta")
        # ``controlData`` is the JSON-safe animation spelling of the
        # engine's ``control_data``; accept either.
        control_data = (audio_payload.get("controlData")
                        or audio_payload.get("control_data"))
    names = needed_synthdefs(events, meta, control_data)
    if record:
        names = set(names) | needed_stem_decoders(meta)
    return names if names else None



def _payload_json_memo(fig):
    """Serialize fig.audio_payload once per figure — to_html runs on every
    display/update and the payload dump dominates it."""
    cached = getattr(fig, '_payload_json_cache', None)
    if cached is not None:
        return cached
    payload = fig.audio_payload
    payload_json = _script_json(payload) if payload else "null"
    try:
        fig._payload_json_cache = payload_json
    except AttributeError:
        pass  # __slots__ without the cache attr: skip memoization
    return payload_json


class AnimatedLattice3dFigure:
    """Animated Three.js 3D lattice figure with step-by-step path reveal.

    Wraps a ``ThreejsLatticeData`` scene with playback controls that
    progressively show path edges and update node colours.  Optional
    audio events are dispatched through the SuperSonic scheduler.

    Parameters
    ----------
    scene_data : ThreejsLatticeData
        Pre-built Three.js scene descriptor.
    audio_payload : dict or None, optional
        SuperSonic-compatible event payload for audio playback.
    dur : float, optional
        Seconds between animation steps.
    """

    def __init__(self, scene_data, audio_payload=None, dur=0.5, ring_time=5, loop=False):
        self.scene_data = scene_data
        self.audio_payload = audio_payload
        self.dur = dur
        self.ring_time = ring_time
        self.loop = loop
        self.widget_id = f"klotho_3d_{uuid.uuid4().hex[:8]}"

    def _nav_html(self, wid):
        return ""

    def _controller_js(self, wid):
        playback_js = build_playback_js(wid, self.dur * 1000, ring_time=self.ring_time, loop=self.loop)
        return '''
    var totalSteps = pathSteps.length;

    function hideAllPath() {
        for (var i = 0; i < stepGroups.length; i++) {
            var g = stepGroups[i];
            if (g) { for (var j = 0; j < g.length; j++) g[j].visible = false; }
        }
        if (startHalo) startHalo.visible = false;
        if (endHalo) endHalo.visible = false;
        dimAllNodes();
    }

    function showAllPath() {
        for (var i = 0; i < stepGroups.length; i++) {
            var g = stepGroups[i];
            if (g) { for (var j = 0; j < g.length; j++) g[j].visible = true; }
        }
        if (startHalo) startHalo.visible = true;
        if (endHalo) endHalo.visible = true;
        highlightAllPathNodes();
    }

    function revealStep(stepIdx) {
        if (stepIdx === 0) {
            hideAllPath();
            if (startHalo) startHalo.visible = true;
            highlightNodeAt(0);
            return;
        }
        var edgeIdx = stepIdx - 1;
        if (edgeIdx >= 0 && edgeIdx < stepGroups.length) {
            var g = stepGroups[edgeIdx];
            if (g) { for (var j = 0; j < g.length; j++) g[j].visible = true; }
        }
        highlightNodeAt(stepIdx);
        if (stepIdx >= totalSteps && endHalo) {
            endHalo.visible = true;
        }
    }

    function onReset() { showAllPath(); }
    function onBeforePlay() { hideAllPath(); }
    function onStep(stepIdx) { revealStep(stepIdx); }

''' + playback_js

    def to_html(self, **kwargs):
        """Return a self-contained HTML string for Jupyter display."""
        sd = self.scene_data
        wid = self.widget_id

        cdn_html = build_session_preamble(include_threejs=True)
        controls_html = build_control_bar_html(wid)
        nav_html = self._nav_html(wid)
        scripts_html = build_scripts_html(
            needed_synthdefs=_extract_needed_synthdefs(self.audio_payload))

        scene_json = _script_json(sd.scene_data)
        steps_json = _script_json(sd.path_steps)
        halo_json = _script_json(sd.halo_data)
        payload_json = _payload_json_memo(self)

        w = sd.width_px
        h = sd.height_px
        title_escaped = sd.title.replace("'", "\\'").replace('"', '\\"')

        threejs_cdn = THREEJS_CDN
        orbit_cdn = THREEJS_ORBIT_CDN
        trackball_cdn = THREEJS_TRACKBALL_CDN

        controller_js = self._controller_js(wid)

        html = f'''
{cdn_html}
<div id="{wid}_wrap" style="position:relative;width:{w}px;background:black;">
    <div id="{wid}_title" style="
        color:white;font-family:Arial,sans-serif;font-size:14px;
        text-align:center;padding:8px 0 4px 0;pointer-events:none;
        display:{'block' if title_escaped else 'none'};
    ">{title_escaped}</div>
    <canvas id="{wid}_canvas" style="display:block;width:{w}px;height:{h}px;"></canvas>
    <div id="{wid}_tooltip" style="
        display:none;position:absolute;pointer-events:none;top:0;left:0;
        background:rgba(30,30,30,0.92);color:white;font-family:monospace;
        font-size:11px;padding:6px 10px;border-radius:4px;
        white-space:pre;max-width:300px;z-index:10;
    "></div>
    <div id="{wid}_transport" style="
        display:flex;align-items:center;gap:12px;
        background:#1a1a1a;padding:4px 10px;font-family:Arial,sans-serif;
        font-size:11px;color:#aaa;width:{w}px;box-sizing:border-box;
    ">
        <label style="display:flex;align-items:center;gap:4px;white-space:nowrap;">
            Node size
            <input id="{wid}_nodeSize" type="range" min="0.5" max="10" step="0.5" value="2"
                   style="width:80px;accent-color:#666;">
        </label>
        <span style="flex:1;"></span>
        <button id="{wid}_btnReset" style="
            background:#222;color:#aaa;border:1px solid #444;border-radius:3px;
            padding:1px 8px;font-size:11px;cursor:pointer;
        ">Reset</button>
        <button id="{wid}_btnOrbit" style="
            background:#444;color:white;border:1px solid #666;border-radius:3px;
            padding:1px 8px;font-size:11px;cursor:pointer;
        ">Orbit</button>
        <button id="{wid}_btnTrackball" style="
            background:#222;color:#888;border:1px solid #444;border-radius:3px;
            padding:1px 8px;font-size:11px;cursor:pointer;
        ">Trackball</button>
    </div>
</div>
{controls_html}
{nav_html}
{scripts_html}
<script type="module">
(function _klotho3dInit() {{
    if (typeof THREE === "undefined") {{
        if (!document.querySelector('script[data-klotho-three]')) {{
            var s = document.createElement("script");
            s.src = "{threejs_cdn}";
            s.setAttribute("data-klotho-three", "1");
            (document.head || document.documentElement).appendChild(s);
        }}
        setTimeout(_klotho3dInit, 100);
        return;
    }}
    if (!THREE.OrbitControls) {{
        if (!document.querySelector('script[data-klotho-orbit]')) {{
            var s = document.createElement("script");
            s.src = "{orbit_cdn}";
            s.setAttribute("data-klotho-orbit", "1");
            (document.head || document.documentElement).appendChild(s);
        }}
        setTimeout(_klotho3dInit, 100);
        return;
    }}
    if (!THREE.TrackballControls) {{
        if (!document.querySelector('script[data-klotho-trackball]')) {{
            var s = document.createElement("script");
            s.src = "{trackball_cdn}";
            s.setAttribute("data-klotho-trackball", "1");
            (document.head || document.documentElement).appendChild(s);
        }}
        setTimeout(_klotho3dInit, 100);
        return;
    }}

    var canvas = document.getElementById("{wid}_canvas");
    if (!canvas) {{ setTimeout(_klotho3dInit, 50); return; }}

    var container = document.getElementById("{wid}_wrap");
    var tooltip   = document.getElementById("{wid}_tooltip");

    var sceneData = {scene_json};
    var pathSteps = {steps_json};
    var haloData  = {halo_json};
    var audioPayload = {payload_json};
    var titleText = "{title_escaped}";

    var W = {w}, H = {h};

    var scene = new THREE.Scene();
    scene.background = new THREE.Color(0x000000);
    var _klDimmables = [];

    var camera = new THREE.PerspectiveCamera(50, W / H, 0.01, 1000);

    var axCfg = sceneData.axisConfig;
    var cx = (axCfg.xRange[0] + axCfg.xRange[1]) / 2;
    var cy = (axCfg.yRange[0] + axCfg.yRange[1]) / 2;
    var cz = (axCfg.zRange[0] + axCfg.zRange[1]) / 2;

    var span = Math.max(
        axCfg.xRange[1] - axCfg.xRange[0],
        axCfg.yRange[1] - axCfg.yRange[0],
        axCfg.zRange[1] - axCfg.zRange[0]
    );
    var dist = (span / 2) / Math.tan(THREE.MathUtils.degToRad(camera.fov / 2));
    dist *= 1.3;
    camera.position.set(cx + dist * 0.6, cy + dist * 0.4, cz + dist);
    camera.lookAt(cx, cy, cz);

    var initPos = camera.position.clone();
    var initUp = camera.up.clone();
    var initTarget = new THREE.Vector3(cx, cy, cz);

    if (canvas._klothoRenderer) {{
        try {{ canvas._klothoRenderer.dispose(); }} catch(_) {{}}
    }}
    var renderer = new THREE.WebGLRenderer({{ canvas: canvas, antialias: true }});
    renderer.setSize(W, H);
    renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2));
    canvas._klothoRenderer = renderer;

    function makeOrbitControls() {{
        var c = new THREE.OrbitControls(camera, renderer.domElement);
        c.target.set(cx, cy, cz);
        c.enableDamping = true;
        c.dampingFactor = 0.12;
        c.update();
        return c;
    }}
    function makeTrackballControls() {{
        var c = new THREE.TrackballControls(camera, renderer.domElement);
        c.target.set(cx, cy, cz);
        c.rotateSpeed = 2.0;
        c.zoomSpeed = 1.2;
        c.panSpeed = 0.8;
        c.staticMoving = false;
        c.dynamicDampingFactor = 0.12;
        c.update();
        return c;
    }}

    var controls = makeOrbitControls();
    var controlsMode = "orbit";

    function switchControls(mode) {{
        if (mode === controlsMode) return;
        var oldTarget = controls.target.clone();
        controls.dispose();
        if (mode === "trackball") {{
            controls = makeTrackballControls();
        }} else {{
            controls = makeOrbitControls();
        }}
        controls.target.copy(oldTarget);
        controls.update();
        controlsMode = mode;
        btnOrbit.style.background = mode === "orbit" ? "#444" : "#222";
        btnOrbit.style.color = mode === "orbit" ? "white" : "#888";
        btnOrbit.style.borderColor = mode === "orbit" ? "#666" : "#444";
        btnTrackball.style.background = mode === "trackball" ? "#444" : "#222";
        btnTrackball.style.color = mode === "trackball" ? "white" : "#888";
        btnTrackball.style.borderColor = mode === "trackball" ? "#666" : "#444";
    }}

    var btnOrbit = document.getElementById("{wid}_btnOrbit");
    var btnTrackball = document.getElementById("{wid}_btnTrackball");
    var btnReset = document.getElementById("{wid}_btnReset");
    btnOrbit.addEventListener("click", function() {{ switchControls("orbit"); }});
    btnTrackball.addEventListener("click", function() {{ switchControls("trackball"); }});

    var baseNodeSize = sceneData.nodeSize;
    var nodeSizeSlider = document.getElementById("{wid}_nodeSize");
    nodeSizeSlider.value = baseNodeSize;
    nodeSizeSlider.addEventListener("input", function() {{
        var s = parseFloat(this.value) / baseNodeSize;
        for (var i = 0; i < nodeMeshes.length; i++) nodeMeshes[i].scale.setScalar(s);
    }});

    btnReset.addEventListener("click", function() {{
        camera.position.copy(initPos);
        camera.up.copy(initUp);
        camera.lookAt(initTarget);
        controls.dispose();
        if (controlsMode === "trackball") {{
            controls = makeTrackballControls();
        }} else {{
            controls = makeOrbitControls();
        }}
        controls.target.copy(initTarget);
        controls.update();
        nodeSizeSlider.value = baseNodeSize;
        for (var i = 0; i < nodeMeshes.length; i++) nodeMeshes[i].scale.setScalar(1);
    }});

    (function renderLoop() {{
        requestAnimationFrame(renderLoop);
        controls.update();
        renderer.render(scene, camera);
    }})();

    if (sceneData.gridEdges.length > 0) {{
        var gVerts = new Float32Array(sceneData.gridEdges.length * 6);
        for (var i = 0; i < sceneData.gridEdges.length; i++) {{
            var e = sceneData.gridEdges[i];
            gVerts[i*6]   = e[0]; gVerts[i*6+1] = e[1]; gVerts[i*6+2] = e[2];
            gVerts[i*6+3] = e[3]; gVerts[i*6+4] = e[4]; gVerts[i*6+5] = e[5];
        }}
        var gGeom = new THREE.BufferGeometry();
        gGeom.setAttribute("position", new THREE.BufferAttribute(gVerts, 3));
        var gMat = new THREE.LineBasicMaterial({{ color: sceneData.gridEdgeColor }});
        var gridLines = new THREE.LineSegments(gGeom, gMat);
        scene.add(gridLines);
        _klDimmables.push(gridLines);
    }}

    if (sceneData.highlightEdges.length > 0) {{
        var hVerts = new Float32Array(sceneData.highlightEdges.length * 6);
        for (var i = 0; i < sceneData.highlightEdges.length; i++) {{
            var e = sceneData.highlightEdges[i];
            hVerts[i*6]   = e[0]; hVerts[i*6+1] = e[1]; hVerts[i*6+2] = e[2];
            hVerts[i*6+3] = e[3]; hVerts[i*6+4] = e[4]; hVerts[i*6+5] = e[5];
        }}
        var hGeom = new THREE.BufferGeometry();
        hGeom.setAttribute("position", new THREE.BufferAttribute(hVerts, 3));
        var hMat = new THREE.LineBasicMaterial({{ color: 0xffffff, linewidth: 2 }});
        var hlLines = new THREE.LineSegments(hGeom, hMat);
        scene.add(hlLines);
        _klDimmables.push(hlLines);
    }}

    var nodeCount = sceneData.nodes.length;
    var dimColor = new THREE.Color(sceneData.dimmedNodeColor);
    var pathNodeIndices = sceneData.pathNodeIndices || [];
    var pathNodeColors = sceneData.pathNodeColors || [];
{THREEJS_NODE_MESHES_JS}

    function dimAllNodes() {{
        for (var i = 0; i < nodeMeshes.length; i++) nodeMeshes[i].material.color.copy(dimColor);
    }}
    function highlightAllPathNodes() {{
        for (var i = 0; i < pathNodeIndices.length; i++) {{
            var idx = pathNodeIndices[i];
            var col = pathNodeColors[i] || "#ffffff";
            if (idx >= 0 && idx < nodeMeshes.length) nodeMeshes[idx].material.color.set(col);
        }}
    }}
    function highlightNodeAt(stepIdx) {{
        if (stepIdx >= 0 && stepIdx < pathNodeIndices.length) {{
            var idx = pathNodeIndices[stepIdx];
            var col = pathNodeColors[stepIdx] || "#ffffff";
            if (idx >= 0 && idx < nodeMeshes.length) nodeMeshes[idx].material.color.set(col);
        }}
    }}

    function makeTextSprite(text, color) {{
        var c2 = document.createElement("canvas");
        var ctx = c2.getContext("2d");
        c2.width = 128; c2.height = 48;
        ctx.fillStyle = color || "#ffffff";
        ctx.font = "24px monospace";
        ctx.textAlign = "center";
        ctx.textBaseline = "middle";
        ctx.fillText(text, 64, 24);
        var tex = new THREE.CanvasTexture(c2);
        var mat = new THREE.SpriteMaterial({{ map: tex, transparent: true }});
        var sprite = new THREE.Sprite(mat);
        sprite.scale.set(0.5, 0.2, 1);
        return sprite;
    }}

    var labels = axCfg.labels;
    var tickOff = 0.3;
    if (labels[0]) {{
        axCfg.xTicks.forEach(function(t) {{
            var s = makeTextSprite(String(t));
            s.position.set(t, axCfg.yRange[0] - tickOff, axCfg.zRange[0] - tickOff);
            scene.add(s);
        }});
        var xl = makeTextSprite(labels[0], "#aaaaaa");
        xl.position.set(cx, axCfg.yRange[0] - tickOff * 2.5, axCfg.zRange[0] - tickOff * 2.5);
        xl.scale.set(0.7, 0.25, 1);
        scene.add(xl);
    }}
    if (labels[1]) {{
        axCfg.yTicks.forEach(function(t) {{
            var s = makeTextSprite(String(t));
            s.position.set(axCfg.xRange[0] - tickOff, t, axCfg.zRange[0] - tickOff);
            scene.add(s);
        }});
        var yl = makeTextSprite(labels[1], "#aaaaaa");
        yl.position.set(axCfg.xRange[0] - tickOff * 2.5, cy, axCfg.zRange[0] - tickOff * 2.5);
        yl.scale.set(0.7, 0.25, 1);
        scene.add(yl);
    }}
    if (labels[2]) {{
        axCfg.zTicks.forEach(function(t) {{
            var s = makeTextSprite(String(t));
            s.position.set(axCfg.xRange[0] - tickOff, axCfg.yRange[0] - tickOff, t);
            scene.add(s);
        }});
        var zl = makeTextSprite(labels[2], "#aaaaaa");
        zl.position.set(axCfg.xRange[0] - tickOff * 2.5, axCfg.yRange[0] - tickOff * 2.5, cz);
        zl.scale.set(0.7, 0.25, 1);
        scene.add(zl);
    }}

    function makeTube(pts, radius, color, opacity) {{
        var vecs = pts.map(function(p) {{ return new THREE.Vector3(p[0], p[1], p[2]); }});
        var curve = (vecs.length === 2)
            ? new THREE.LineCurve3(vecs[0], vecs[1])
            : new THREE.CatmullRomCurve3(vecs, false, "catmullrom", 0);
        var segs = Math.max(vecs.length * 4, 8);
        var geo = new THREE.TubeGeometry(curve, segs, radius, 6, false);
        var mat = new THREE.MeshBasicMaterial({{ color: color, transparent: opacity < 1, opacity: opacity }});
        return new THREE.Mesh(geo, mat);
    }}

    var stepGroups = [];
    for (var si = 0; si < pathSteps.length; si++) {{
        var step = pathSteps[si];
        if (!step) {{ stepGroups.push(null); continue; }}
        var pts = step.polyline;
        var group = [];

        var glowTube = makeTube(pts, 0.018, 0xffffff, 0.25);
        glowTube.visible = true;
        scene.add(glowTube);
        group.push(glowTube);
        _klDimmables.push(glowTube);

        var colTube = makeTube(pts, 0.012, step.color, 1.0);
        colTube.visible = true;
        scene.add(colTube);
        group.push(colTube);
        _klDimmables.push(colTube);

        var coneH = 0.12, coneR = 0.04;
        var coneGeo = new THREE.ConeGeometry(coneR, coneH, 8);
        coneGeo.translate(0, coneH / 2, 0);
        coneGeo.rotateX(Math.PI / 2);
        var cone = new THREE.Mesh(coneGeo, new THREE.MeshBasicMaterial({{ color: step.color }}));
        cone.position.set(step.arrow_pos[0], step.arrow_pos[1], step.arrow_pos[2]);
        var dir = new THREE.Vector3(step.arrow_dir[0], step.arrow_dir[1], step.arrow_dir[2]).normalize();
        var quat = new THREE.Quaternion().setFromUnitVectors(new THREE.Vector3(0, 0, 1), dir);
        cone.setRotationFromQuaternion(quat);
        cone.visible = true;
        scene.add(cone);
        group.push(cone);
        _klDimmables.push(cone);

        stepGroups.push(group);
    }}

{THREEJS_SHAPE_EDGES_JS}

    function makeHaloSprite(hex, size) {{
        var c2 = document.createElement("canvas");
        c2.width = 64; c2.height = 64;
        var ctx = c2.getContext("2d");
        var r = parseInt(hex.slice(1,3),16), g = parseInt(hex.slice(3,5),16), b = parseInt(hex.slice(5,7),16);
        var grad = ctx.createRadialGradient(32,32,0, 32,32,32);
        grad.addColorStop(0, "rgba("+r+","+g+","+b+",0.6)");
        grad.addColorStop(0.7, "rgba("+r+","+g+","+b+",0.15)");
        grad.addColorStop(1, "rgba("+r+","+g+","+b+",0)");
        ctx.fillStyle = grad;
        ctx.fillRect(0,0,64,64);
        var tex = new THREE.CanvasTexture(c2);
        var mat = new THREE.SpriteMaterial({{ map: tex, transparent: true }});
        var sprite = new THREE.Sprite(mat);
        sprite.scale.set(size, size, 1);
        return sprite;
    }}

    var startHalo = null, endHalo = null;
    if (haloData) {{
        startHalo = makeHaloSprite(haloData.start.color, 0.55);
        startHalo.position.set(haloData.start.pos[0], haloData.start.pos[1], haloData.start.pos[2]);
        startHalo.visible = true;
        scene.add(startHalo);
        _klDimmables.push(startHalo);

        endHalo = makeHaloSprite(haloData.end.color, 0.55);
        endHalo.position.set(haloData.end.pos[0], haloData.end.pos[1], haloData.end.pos[2]);
        endHalo.visible = true;
        scene.add(endHalo);
        _klDimmables.push(endHalo);
    }}

    if (pathNodeIndices.length > 0) highlightAllPathNodes();

    var raycaster = new THREE.Raycaster();
    var mouse = new THREE.Vector2();
    var hoveredIdx = -1;
    var _nodeFreqs3d = sceneData.nodeFreqs || null;
    var _isActive3d = sceneData.isActive || null;

    container.addEventListener("mousemove", function(ev) {{
        var rect = canvas.getBoundingClientRect();
        mouse.x = ((ev.clientX - rect.left) / rect.width) * 2 - 1;
        mouse.y = -((ev.clientY - rect.top) / rect.height) * 2 + 1;
        raycaster.setFromCamera(mouse, camera);
        var hits = raycaster.intersectObjects(nodeMeshes, false);
        if (hits.length > 0) {{
            var idx = hits[0].object.userData.nodeIdx;
            if (idx !== hoveredIdx) {{
                hoveredIdx = idx;
                tooltip.textContent = sceneData.hoverData[idx];
                if (_isActive3d) {{
                    if (_isActive3d[idx]) {{
                        tooltip.style.background = "rgba(245,245,245,0.95)";
                        tooltip.style.color = "#222";
                    }} else {{
                        tooltip.style.background = "rgba(30,30,30,0.92)";
                        tooltip.style.color = "#eee";
                    }}
                }}
                tooltip.style.display = "block";
            }}
            tooltip.style.left = (ev.clientX - rect.left + 12) + "px";
            tooltip.style.top  = (ev.clientY - rect.top  + 12) + "px";
            canvas.style.cursor = _nodeFreqs3d ? "pointer" : "default";
        }} else {{
            hoveredIdx = -1;
            tooltip.style.display = "none";
            canvas.style.cursor = "default";
        }}
    }});
    container.addEventListener("mouseleave", function() {{
        hoveredIdx = -1;
        tooltip.style.display = "none";
        canvas.style.cursor = "default";
    }});

{THREEJS_CLICK_PREVIEW_JS}

{controller_js}
}})();
</script>
'''
        return html



class AnimatedRTSvgFigure:
    """Animated SVG figure for rhythm-tree leaf-by-leaf playback.

    Highlights successive leaf nodes and their ancestor paths inside an
    SVG rhythm-tree diagram, optionally synchronised with audio events.

    Parameters
    ----------
    svg_data : SvgRTData
        Pre-built SVG data for the rhythm tree.
    audio_payload : dict or None, optional
        SuperSonic-compatible event payload for audio playback.
    dur : float, optional
        Seconds between animation steps.
    glow : bool, optional
        Enable halo glow on the active leaf node.
    """

    def __init__(self, svg_data, audio_payload=None, dur=0.5, glow=False, ring_time=5, loop=False):
        self.svg_data = svg_data
        self.audio_payload = audio_payload
        self.dur = dur
        self.glow = glow
        self.ring_time = ring_time
        self.loop = loop
        self.widget_id = f"klotho_svg_{uuid.uuid4().hex[:8]}"

    def to_html(self, **kwargs):
        """Return a self-contained HTML string for Jupyter display."""
        sd = self.svg_data
        wid = self.widget_id

        cdn_html = build_session_preamble()
        controls_html = build_control_bar_html(wid)
        scripts_html = build_scripts_html(
            needed_synthdefs=_extract_needed_synthdefs(self.audio_payload))

        leaf_path_ids_json = _script_json(sd.leaf_path_ids)
        all_anim_ids_json = _script_json(sd.all_animated_ids)
        leaf_halo_ids_json = _script_json(sd.leaf_halo_ids)
        leaf_x_json = _script_json(sd.leaf_x_positions)
        bright_json = _script_json(sd.leaf_bright_colors)
        base_json = _script_json(sd.leaf_base_colors)

        node_to_ids_json = _script_json({str(k): v for k, v in sd.node_to_ids.items()})
        leaf_ancestors_json = _script_json([[str(n) for n in path] for path in sd.leaf_ancestors])

        payload_json = _payload_json_memo(self)

        playback_js = build_playback_js(wid, self.dur * 1000, use_gt_for_boundary=False, ring_time=self.ring_time, loop=self.loop)

        html = f'''
{cdn_html}
{sd.svg_str}
{controls_html}
{scripts_html}
<script type="module">
(function() {{
    var elCache = {{}};
    function getEl(id) {{ if (!elCache[id]) elCache[id] = document.getElementById(id); return elCache[id]; }}

    var leafPathIds = {leaf_path_ids_json};
    var allAnimIds = {all_anim_ids_json};
    var leafHaloIds = {leaf_halo_ids_json};
    var leafXPositions = {leaf_x_json};
    var brightColors = {bright_json};
    var baseColors = {base_json};
    var nodeToIds = {node_to_ids_json};
    var leafAncestors = {leaf_ancestors_json};
    var audioPayload = {payload_json};
    var glowEnabled = {'true' if self.glow else 'false'};
    var totalSteps = leafAncestors.length;

    var prevPathSet = null, prevBrightened = [], prevHaloIds = [];

    function resetAll() {{
        for (var i = 0; i < prevBrightened.length; i++) {{ var el = getEl(prevBrightened[i].id); if (el) el.setAttribute("fill", prevBrightened[i].base); }}
        prevBrightened = [];
        for (var i = 0; i < prevHaloIds.length; i++) {{ var el = getEl(prevHaloIds[i]); if (el) el.style.display = "none"; }}
        prevHaloIds = [];
        for (var i = 0; i < allAnimIds.length; i++) {{ var el = getEl(allAnimIds[i]); if (el) el.style.opacity = ""; }}
        prevPathSet = null;
    }}

    function highlightLeaf(leafIdx) {{
        if (leafIdx < 0 || leafIdx >= totalSteps) return;
        var currIds = leafPathIds[leafIdx];
        var currSet = new Set(currIds);
        var leafNodeId = leafAncestors[leafIdx][leafAncestors[leafIdx].length - 1];
        var leafElIds = nodeToIds[leafNodeId] || [];

        if (prevPathSet === null) {{
            for (var i = 0; i < allAnimIds.length; i++) {{
                var el = getEl(allAnimIds[i]);
                if (el) el.style.opacity = currSet.has(allAnimIds[i]) ? "1" : "0.15";
            }}
        }} else {{
            prevPathSet.forEach(function(eid) {{ if (!currSet.has(eid)) {{ var el = getEl(eid); if (el) el.style.opacity = "0.15"; }} }});
            currSet.forEach(function(eid) {{ if (!prevPathSet.has(eid)) {{ var el = getEl(eid); if (el) el.style.opacity = "1"; }} }});
        }}

        for (var i = 0; i < prevBrightened.length; i++) {{ var el = getEl(prevBrightened[i].id); if (el) el.setAttribute("fill", prevBrightened[i].base); }}
        var newBrightened = [];
        for (var i = 0; i < leafElIds.length; i++) {{
            var eid = leafElIds[i], bright = brightColors[eid];
            if (bright) {{ var el = getEl(eid); if (el) {{ el.setAttribute("fill", bright); newBrightened.push({{id: eid, base: baseColors[eid]}}); }} }}
        }}

        for (var i = 0; i < prevHaloIds.length; i++) {{ var el = getEl(prevHaloIds[i]); if (el) el.style.display = "none"; }}
        var newHaloIds = [];
        if (leafIdx < leafHaloIds.length) {{
            var group = leafHaloIds[leafIdx];
            if (group && group.length > 0) {{
                var toShow = glowEnabled ? group : [group[group.length - 1]];
                for (var i = 0; i < toShow.length; i++) {{ var el = getEl(toShow[i]); if (el) el.style.display = ""; newHaloIds.push(toShow[i]); }}
            }}
        }}
        prevPathSet = currSet; prevBrightened = newBrightened; prevHaloIds = newHaloIds;
    }}

    function onReset() {{ resetAll(); }}
    function onBeforePlay() {{}}
    function onStep(stepIdx) {{ highlightLeaf(stepIdx); }}

    {playback_js}
}})();
</script>
'''
        return html


class AnimatedTimelineSvgFigure:
    """Animated SVG figure for multi-lane temporal-container playback.

    Unlike :class:`AnimatedRTSvgFigure`, which dims everything outside
    the active leaf's ancestor path, this figure uses additive "pulse"
    highlighting: each step brightens its segment (and shows its halo),
    then reverts after the event's real duration.  This is required for
    :class:`TemporalBlock`, where multiple rows sound simultaneously.

    Parameters
    ----------
    svg_data : SvgTimelineData
        Pre-built SVG data for the temporal container.
    audio_payload : dict or list or None, optional
        SuperSonic event payload for audio playback.
    dur : float, optional
        Seconds between animation steps (no-audio fallback only).
    glow : bool, optional
        Enable halo glow on active segments.
    """

    def __init__(self, svg_data, audio_payload=None, dur=0.5, glow=False,
                 ring_time=5, loop=False, record=False, binaural=False):
        from klotho.utils.playback.supersonic.engine import spatial_geometry

        self.svg_data = svg_data
        self.audio_payload = audio_payload
        self.dur = dur
        self.glow = glow
        self.ring_time = ring_time
        self.loop = loop
        self.record = bool(record)
        self.binaural = bool(binaural)
        payload_meta = (audio_payload or {}).get("meta") \
            if isinstance(audio_payload, dict) else None
        self._geometry = spatial_geometry(payload_meta)
        # The same two refusals SuperSonicEngine makes, for the same reason:
        # a binaural pass with nothing to decode would fall back to plain
        # stems in silence.
        if self.binaural and not self.record:
            raise ValueError(
                "binaural=True is a recording option (it decodes the stems "
                "through the headphone fold); pass record=True as well.")
        if self.binaural and self._geometry is None:
            raise ValueError(
                "binaural=True needs a speaker array with positions, and this "
                "score has no geometry to fold with. Declare the track with a "
                "SpeakerArray -- score.track(name, speakers=SpeakerArray."
                "grid(...)) -- or drop binaural=.")
        self.widget_id = f"klotho_svg_{uuid.uuid4().hex[:8]}"

    def to_html(self, **kwargs):
        """Return a self-contained HTML string for Jupyter display."""
        sd = self.svg_data
        wid = self.widget_id

        cdn_html = build_session_preamble()
        payload_meta = (self.audio_payload or {}).get("meta") \
            if isinstance(self.audio_payload, dict) else None
        stems = self.record and bool((payload_meta or {}).get("groups"))
        binaural = (self.binaural if (self.record and self._geometry is not None)
                    else None)
        controls_html = build_control_bar_html(wid, record=self.record, stems=stems,
                                               binaural=binaural)
        scripts_html = build_scripts_html(
            needed_synthdefs=_extract_needed_synthdefs(self.audio_payload,
                                                       record=self.record))
        recorder_js = build_recorder_js(self.record)

        step_ids_json = _script_json(sd.step_element_ids)
        step_halo_ids_json = _script_json(sd.step_halo_ids)
        step_durs_json = _script_json(sd.step_durations)
        bright_json = _script_json(sd.step_bright_colors)
        base_json = _script_json(sd.step_base_colors)

        payload_json = _payload_json_memo(self)

        playback_js = build_playback_js(wid, self.dur * 1000, use_gt_for_boundary=False,
                                        ring_time=self.ring_time, loop=self.loop)

        html = f'''
{cdn_html}
{sd.svg_str}
{controls_html}
{scripts_html}
<script type="module">
{recorder_js}
(function() {{
    var elCache = {{}};
    function getEl(id) {{ if (!elCache[id]) elCache[id] = document.getElementById(id); return elCache[id]; }}

    var stepIds = {step_ids_json};
    var stepHaloIds = {step_halo_ids_json};
    var stepDurs = {step_durs_json};
    var brightColors = {bright_json};
    var baseColors = {base_json};
    var audioPayload = {payload_json};
    var glowEnabled = {'true' if self.glow else 'false'};
    var totalSteps = stepIds.length;

    var stepTimers = {{}};

    function revertStep(idx) {{
        var ids = stepIds[idx] || [];
        for (var i = 0; i < ids.length; i++) {{
            var el = getEl(ids[i]);
            if (el) el.setAttribute("fill", baseColors[ids[i]]);
        }}
        var halos = stepHaloIds[idx] || [];
        for (var i = 0; i < halos.length; i++) {{
            var el = getEl(halos[i]);
            if (el) el.style.display = "none";
        }}
    }}

    function scrollToStep(el) {{
        if (!el || !el.ownerSVGElement) return;
        var scroller = el.ownerSVGElement.parentElement;
        if (!scroller || scroller.scrollWidth <= scroller.clientWidth) return;
        var r = el.getBoundingClientRect();
        var sr = scroller.getBoundingClientRect();
        if (r.left < sr.left || r.right > sr.right) {{
            scroller.scrollLeft += (r.left + r.width / 2) - (sr.left + sr.width / 2);
        }}
    }}

    function pulseStep(idx) {{
        if (idx < 0 || idx >= totalSteps) return;
        var ids = stepIds[idx] || [];
        for (var i = 0; i < ids.length; i++) {{
            var eid = ids[i], bright = brightColors[eid];
            var el = getEl(eid);
            if (el && bright) el.setAttribute("fill", bright);
        }}
        if (ids.length > 0) scrollToStep(getEl(ids[0]));
        var halos = stepHaloIds[idx] || [];
        for (var i = 0; i < halos.length; i++) {{
            var el = getEl(halos[i]);
            if (el) el.style.display = "";
        }}
        var ms = Math.max(90, Math.min((stepDurs[idx] || 0.25) * 1000, 1500));
        if (stepTimers[idx]) clearTimeout(stepTimers[idx]);
        stepTimers[idx] = setTimeout(function() {{
            revertStep(idx);
            delete stepTimers[idx];
        }}, ms);
    }}

    function resetAll() {{
        for (var key in stepTimers) {{
            clearTimeout(stepTimers[key]);
        }}
        stepTimers = {{}};
        for (var i = 0; i < totalSteps; i++) revertStep(i);
    }}

    function scrollToStart() {{
        if (totalSteps === 0) return;
        var ids = stepIds[0] || [];
        var el = ids.length > 0 ? getEl(ids[0]) : null;
        if (el && el.ownerSVGElement && el.ownerSVGElement.parentElement) {{
            el.ownerSVGElement.parentElement.scrollLeft = 0;
        }}
    }}

    function onReset() {{ resetAll(); }}
    function onBeforePlay() {{ resetAll(); scrollToStart(); }}
    function onStep(stepIdx) {{ pulseStep(stepIdx); }}

    {playback_js}
}})();
</script>
'''
        return html


class AnimatedLatticeSvgFigure:
    """Animated SVG figure for step-by-step lattice path traversal.

    Progressively reveals path edges and updates node colours inside a
    2D SVG lattice diagram, optionally synchronised with audio events.

    Parameters
    ----------
    svg_data : SvgLatticeData or SvgCPSData
        Pre-built SVG data for the lattice or CPS.
    audio_payload : dict or None, optional
        SuperSonic-compatible event payload for audio playback.
    dur : float, optional
        Seconds between animation steps.
    """

    def __init__(self, svg_data, audio_payload=None, dur=0.5, ring_time=5, loop=False):
        self.svg_data = svg_data
        self.audio_payload = audio_payload
        self.dur = dur
        self.ring_time = ring_time
        self.loop = loop
        self.widget_id = f"klotho_slat_{uuid.uuid4().hex[:8]}"

    def to_html(self, **kwargs):
        """Return a self-contained HTML string for Jupyter display."""
        sd = self.svg_data
        wid = self.widget_id

        cdn_html = build_session_preamble()
        controls_html = build_control_bar_html(wid)
        scripts_html = build_scripts_html(
            needed_synthdefs=_extract_needed_synthdefs(self.audio_payload))

        steps_json = _script_json(sd.step_group_ids)
        halos_json = _script_json(sd.halo_ids)
        all_path_json = _script_json(sd.all_path_ids)
        node_ids_json = _script_json(getattr(sd, 'all_node_ids', []))
        path_node_indices_json = _script_json(getattr(sd, 'path_node_indices', []))
        path_node_colors_json = _script_json(getattr(sd, 'path_node_colors', []))
        dimmed_color = getattr(sd, 'dimmed_node_color', '#111111')
        payload_json = _payload_json_memo(self)

        playback_js = build_playback_js(wid, self.dur * 1000, ring_time=self.ring_time, loop=self.loop)

        html = f'''
{cdn_html}
{sd.svg_str}
{controls_html}
{scripts_html}
<script type="module">
(function() {{
    var steps = {steps_json};
    var haloIds = {halos_json};
    var allPathIds = {all_path_json};
    var audioPayload = {payload_json};
    var allNodeIds = {node_ids_json};
    var pathNodeIndices = {path_node_indices_json};
    var pathNodeColors = {path_node_colors_json};
    var dimmedColor = "{dimmed_color}";
    var totalSteps = steps.length;

    function dimAllNodes() {{
        for (var i = 0; i < allNodeIds.length; i++) {{
            var el = document.getElementById(allNodeIds[i]);
            if (el) el.setAttribute("fill", dimmedColor);
        }}
    }}
    function highlightAllPathNodes() {{
        for (var i = 0; i < pathNodeIndices.length; i++) {{
            var idx = pathNodeIndices[i];
            var col = pathNodeColors[i] || "white";
            if (idx >= 0 && idx < allNodeIds.length) {{
                var el = document.getElementById(allNodeIds[idx]);
                if (el) el.setAttribute("fill", col);
            }}
        }}
    }}
    function highlightNodeAt(stepIdx) {{
        if (stepIdx >= 0 && stepIdx < pathNodeIndices.length) {{
            var idx = pathNodeIndices[stepIdx];
            var col = pathNodeColors[stepIdx] || "white";
            if (idx >= 0 && idx < allNodeIds.length) {{
                var el = document.getElementById(allNodeIds[idx]);
                if (el) el.setAttribute("fill", col);
            }}
        }}
    }}

    function hideAllPath() {{
        for (var i = 0; i < allPathIds.length; i++) {{
            var el = document.getElementById(allPathIds[i]);
            if (el) el.style.display = "none";
        }}
        dimAllNodes();
    }}

    function showAllPath() {{
        for (var i = 0; i < allPathIds.length; i++) {{
            var el = document.getElementById(allPathIds[i]);
            if (el) el.style.display = "";
        }}
        highlightAllPathNodes();
    }}

    function revealStep(stepIdx) {{
        if (stepIdx === 0) {{
            hideAllPath();
            if (haloIds.length > 0) {{
                var el = document.getElementById(haloIds[0]);
                if (el) el.style.display = "";
            }}
            highlightNodeAt(0);
            return;
        }}
        var edgeIdx = stepIdx - 1;
        if (edgeIdx >= 0 && edgeIdx < steps.length) {{
            var group = steps[edgeIdx];
            if (group) {{
                for (var i = 0; i < group.length; i++) {{
                    var el = document.getElementById(group[i]);
                    if (el) el.style.display = "";
                }}
            }}
        }}
        highlightNodeAt(stepIdx);
        if (stepIdx >= totalSteps && haloIds.length > 1) {{
            var el = document.getElementById(haloIds[1]);
            if (el) el.style.display = "";
        }}
    }}

    function onReset() {{ showAllPath(); }}
    function onBeforePlay() {{ hideAllPath(); }}
    function onStep(stepIdx) {{ revealStep(stepIdx); }}

    {playback_js}
}})();
</script>
'''
        return html


AnimatedCPSSvgFigure = AnimatedLatticeSvgFigure
"""Alias for ``AnimatedLatticeSvgFigure`` used for CPS path animations."""


class AnimatedNodeSelectSvgFigure:
    """Per-step node "select" animation for lattice-like 2D SVG figures.

    Unlike :class:`AnimatedLatticeSvgFigure`, no path edges are drawn:
    each step reproduces the click-to-hear visual — the active node lights
    up white while every other node and edge dims — then the original
    fills are restored when playback stops. Used for the default
    ``plot(cps).play()`` scale run, where octave-equivalent steps select
    the same node.

    Parameters
    ----------
    svg_data : SvgCPSData
        Pre-built SVG data (no path/shape).
    select_node_indices : list of int
        For each animation step, the index into ``svg_data.all_node_ids``
        of the node to select (-1 for no highlight).
    audio_payload : dict or None, optional
        SuperSonic event payload for audio playback.
    dur : float, optional
        Seconds between animation steps (no-audio fallback only).
    """

    def __init__(self, svg_data, select_node_indices, audio_payload=None,
                 dur=0.5, ring_time=5, loop=False):
        self.svg_data = svg_data
        self.select_node_indices = list(select_node_indices)
        self.audio_payload = audio_payload
        self.dur = dur
        self.ring_time = ring_time
        self.loop = loop
        self.widget_id = f"klotho_ssel_{uuid.uuid4().hex[:8]}"

    def to_html(self, **kwargs):
        """Return a self-contained HTML string for Jupyter display."""
        sd = self.svg_data
        wid = self.widget_id

        cdn_html = build_session_preamble()
        controls_html = build_control_bar_html(wid)
        scripts_html = build_scripts_html(
            needed_synthdefs=_extract_needed_synthdefs(self.audio_payload))

        node_ids_json = _script_json(sd.all_node_ids)
        select_json = _script_json(self.select_node_indices)
        dimmed_color = getattr(sd, 'dimmed_node_color', '#111111')
        payload_json = _payload_json_memo(self)

        playback_js = build_playback_js(wid, self.dur * 1000, ring_time=self.ring_time, loop=self.loop)

        html = f'''
{cdn_html}
{sd.svg_str}
{controls_html}
{scripts_html}
<script type="module">
(function() {{
    var allNodeIds = {node_ids_json};
    var selectIdx = {select_json};
    var dimmedColor = "{dimmed_color}";
    var audioPayload = {payload_json};

    var savedFills = null;
    var savedEls = null;

    function _snapshot() {{
        if (savedFills !== null) return;
        savedFills = [];
        for (var i = 0; i < allNodeIds.length; i++) {{
            var el = document.getElementById(allNodeIds[i]);
            savedFills[i] = el ? el.getAttribute("fill") : null;
        }}
        savedEls = [];
        var first = document.getElementById(allNodeIds[0]);
        var svg = first && first.ownerSVGElement;
        if (svg) {{
            svg.querySelectorAll("line, path, polygon").forEach(function(el) {{
                savedEls.push({{ el: el, op: el.getAttribute("opacity") }});
            }});
        }}
    }}

    function dimAll() {{
        _snapshot();
        savedEls.forEach(function(s) {{ s.el.setAttribute("opacity", "0.15"); }});
        for (var i = 0; i < allNodeIds.length; i++) {{
            var el = document.getElementById(allNodeIds[i]);
            if (el) el.setAttribute("fill", dimmedColor);
        }}
    }}

    function restoreAll() {{
        if (savedFills === null) return;
        for (var i = 0; i < allNodeIds.length; i++) {{
            var el = document.getElementById(allNodeIds[i]);
            if (el && savedFills[i] !== null) el.setAttribute("fill", savedFills[i]);
        }}
        savedEls.forEach(function(s) {{
            if (s.op === null) s.el.removeAttribute("opacity");
            else s.el.setAttribute("opacity", s.op);
        }});
        savedFills = null;
        savedEls = null;
    }}

    function onBeforePlay() {{ dimAll(); }}
    function onReset() {{ restoreAll(); }}
    function onStep(stepIdx) {{
        dimAll();
        if (stepIdx >= 0 && stepIdx < selectIdx.length) {{
            var idx = selectIdx[stepIdx];
            if (idx >= 0 && idx < allNodeIds.length) {{
                var el = document.getElementById(allNodeIds[idx]);
                if (el) el.setAttribute("fill", "white");
            }}
        }}
    }}

    {playback_js}
}})();
</script>
'''
        return html


class AnimatedLattice3dSelectFigure(AnimatedLattice3dFigure):
    """3D variant of :class:`AnimatedNodeSelectSvgFigure`.

    Reuses the 3D lattice scene scaffolding (grid, nodes, tooltips,
    click-preview) but draws no path tubes: each step dims every node and
    lights the selected one white, restoring the original colours when
    playback stops. ``scene_data['selectNodeIndices']`` carries the
    per-step node indices.
    """

    def __init__(self, scene_data, audio_payload=None, dur=0.5, ring_time=5, loop=False):
        super().__init__(scene_data, audio_payload=audio_payload, dur=dur,
                         ring_time=ring_time, loop=loop)
        self.widget_id = f"klotho_3dsel_{uuid.uuid4().hex[:8]}"

    def _controller_js(self, wid):
        playback_js = build_playback_js(wid, self.dur * 1000, ring_time=self.ring_time, loop=self.loop)
        return '''
    var selectNodeIndices = sceneData.selectNodeIndices || [];
    var _selOrigColors = (sceneData.nodeColors || []).slice();

    function restoreAllNodes() {
        for (var i = 0; i < nodeMeshes.length; i++) {
            nodeMeshes[i].material.color.set(_selOrigColors[i] || "#ffffff");
        }
    }

    function onReset() { restoreAllNodes(); }
    function onBeforePlay() { dimAllNodes(); }
    function onStep(stepIdx) {
        dimAllNodes();
        if (stepIdx >= 0 && stepIdx < selectNodeIndices.length) {
            var idx = selectNodeIndices[stepIdx];
            if (idx >= 0 && idx < nodeMeshes.length) {
                nodeMeshes[idx].material.color.set("#ffffff");
            }
        }
    }

''' + playback_js


class _AnimatedShapeFigureBase:
    """Animated SVG figure for chord / chord-sequence shape playback.

    Cycles through shape groups (chords), highlighting their nodes and
    edges with per-group colouring.  Includes prev/next navigation,
    solo mode, and optional audio synchronisation.

    Parameters
    ----------
    svg_data : SvgLatticeData or SvgCPSData
        Pre-built SVG data containing shape group metadata.
    audio_payload : dict or None, optional
        SuperSonic-compatible event payload for audio playback.
    dur : float, optional
        Seconds between animation steps.
    """

    def __init__(self, svg_data, audio_payload=None, dur=0.5, ring_time=5, loop=False,
                 trail=False):
        self.svg_data = svg_data
        self.audio_payload = audio_payload
        self.dur = dur
        self.ring_time = ring_time
        self.loop = loop
        self.trail = trail
        self.widget_id = f"klotho_shp_{uuid.uuid4().hex[:8]}"

    def to_html(self, **kwargs):
        """Return a self-contained HTML string for Jupyter display."""
        sd = self.svg_data
        wid = self.widget_id

        cdn_html = build_session_preamble()
        controls_html = build_control_bar_html(wid)
        scripts_html = build_scripts_html(
            needed_synthdefs=_extract_needed_synthdefs(self.audio_payload))

        group_node_indices_json = _script_json(sd.shape_group_node_indices)
        group_edge_ids_json = _script_json(sd.shape_group_edge_ids)
        shape_colors_json = _script_json(sd.shape_colors)
        all_shape_edge_ids_json = _script_json(sd.all_shape_edge_ids)
        node_ids_json = _script_json(sd.all_node_ids)
        dimmed_color = sd.dimmed_node_color
        payload_json = _payload_json_memo(self)
        total_groups = len(sd.shape_group_node_indices)
        is_multi = total_groups > 1

        nav_display = "inline-flex" if is_multi else "none"

        shape_js = build_shape_playback_js(
            wid, self.dur * 1000, total_groups,
            ring_time=self.ring_time, loop=self.loop)

        trail_js = ''
        if self.trail:
            trail_opacity = 0.3 if self.trail is True else float(self.trail)
            trail_js = '''
    function renderTrail(history) {
        var seen = {};
        for (var h = history.length - 1; h >= 0; h--) {
            var gi = history[h];
            var col = shapeColors[gi] || "white";
            var idxs = groupNodeIndices[gi] || [];
            for (var i = 0; i < idxs.length; i++) {
                var idx = idxs[i];
                if (idx < 0 || idx >= allNodeIds.length || seen[idx]) continue;
                seen[idx] = true;
                var el = document.getElementById(allNodeIds[idx]);
                if (el) {
                    el.setAttribute("fill", col);
                    el.setAttribute("fill-opacity", "__TRAIL_OPACITY__");
                }
            }
            var edgeIds = groupEdgeIds[gi] || [];
            for (var j = 0; j < edgeIds.length; j++) {
                var eel = document.getElementById(edgeIds[j]);
                if (eel) {
                    eel.style.display = "";
                    eel.style.opacity = "__TRAIL_OPACITY__";
                }
            }
        }
    }
'''.replace('__TRAIL_OPACITY__', str(trail_opacity))

        html = f'''
{cdn_html}
{sd.svg_str}
{controls_html}
{build_nav_controls_html(wid, total_groups, display=nav_display)}
{scripts_html}
<script type="module">
(function() {{
    var groupNodeIndices = {group_node_indices_json};
    var groupEdgeIds = {group_edge_ids_json};
    var shapeColors = {shape_colors_json};
    var allShapeEdgeIds = {all_shape_edge_ids_json};
    var allNodeIds = {node_ids_json};
    var dimmedColor = "{dimmed_color}";
    var audioPayload = {payload_json};

    function dimAllNodes() {{
        for (var i = 0; i < allNodeIds.length; i++) {{
            var el = document.getElementById(allNodeIds[i]);
            if (el) {{
                el.setAttribute("fill", dimmedColor);
                el.removeAttribute("fill-opacity");
            }}
        }}
    }}
    function hideAllShapeEdges() {{
        for (var i = 0; i < allShapeEdgeIds.length; i++) {{
            var el = document.getElementById(allShapeEdgeIds[i]);
            if (el) el.style.display = "none";
        }}
    }}
    function revealGroupVisual(gi, col) {{
        var nodeIdxs = groupNodeIndices[gi] || [];
        for (var i = 0; i < nodeIdxs.length; i++) {{
            var idx = nodeIdxs[i];
            if (idx >= 0 && idx < allNodeIds.length) {{
                var el = document.getElementById(allNodeIds[idx]);
                if (el) {{
                    el.setAttribute("fill", col);
                    el.removeAttribute("fill-opacity");
                }}
            }}
        }}
        var edgeIds = groupEdgeIds[gi] || [];
        for (var i = 0; i < edgeIds.length; i++) {{
            var el = document.getElementById(edgeIds[i]);
            if (el) {{
                el.style.display = "";
                el.style.opacity = "";
            }}
        }}
    }}
    {trail_js}
    {shape_js}
}})();
</script>
'''
        return html


class AnimatedLattice3dShapeFigure(AnimatedLattice3dFigure):
    """Animated Three.js 3D figure for chord / chord-sequence shape playback.

    Reuses the 3D lattice scene scaffolding (grid, nodes, tooltips,
    click-preview) and drives shape-group playback: each group's nodes
    and edges highlight in the group's color while all others dim,
    with prev/next navigation and solo mode matching the 2D shape
    figure.

    Parameters
    ----------
    scene_data : ThreejsLatticeData
        Scene descriptor carrying ``shapeGroupNodeIndices``,
        ``shapeGroupEdges``, and ``shapeColors``.
    audio_payload : dict or None, optional
        SuperSonic event payload for audio playback.
    dur : float, optional
        Seconds between animation steps.
    """

    def __init__(self, scene_data, audio_payload=None, dur=0.5, ring_time=5, loop=False, trail=False):
        super().__init__(scene_data, audio_payload=audio_payload, dur=dur,
                         ring_time=ring_time, loop=loop)
        self.widget_id = f"klotho_3dshp_{uuid.uuid4().hex[:8]}"
        self.trail = trail
        groups = scene_data.scene_data.get('shapeGroupNodeIndices') or []
        self.total_groups = max(1, len(groups))

    def _nav_html(self, wid):
        display = "inline-flex" if self.total_groups > 1 else "none"
        return build_nav_controls_html(wid, self.total_groups, display=display)

    def _controller_js(self, wid):
        shape_js = build_shape_playback_js(
            wid, self.dur * 1000, self.total_groups,
            ring_time=self.ring_time, loop=self.loop)
        trail_js = ''
        if self.trail:
            trail_opacity = 0.35 if self.trail is True else float(self.trail)
            trail_js = '''
    function renderTrail(history) {
        var seen = {};
        for (var h = history.length - 1; h >= 0; h--) {
            var gi = history[h];
            var col = shapeColors[gi] || "#ffffff";
            var idxs = groupNodeIndices[gi] || [];
            for (var i = 0; i < idxs.length; i++) {
                var ix = idxs[i];
                if (ix < 0 || ix >= nodeMeshes.length || seen[ix]) continue;
                seen[ix] = true;
                var m = nodeMeshes[ix].material;
                m.color.set(col);
                m.transparent = true;
                m.depthWrite = false;
                m.opacity = __TRAIL_OPACITY__;
            }
            var objs = shapeEdgeObjs[gi] || [];
            for (var j = 0; j < objs.length; j++) {
                var o = objs[j];
                if (o.userData.klBaseOpacity === undefined)
                    o.userData.klBaseOpacity = o.material.opacity;
                o.visible = true;
                o.material.transparent = true;
                o.material.depthWrite = false;
                o.material.opacity = __TRAIL_OPACITY__;
            }
        }
    }
'''.replace('__TRAIL_OPACITY__', str(trail_opacity))
        return '''
    var groupNodeIndices = sceneData.shapeGroupNodeIndices || [];
    var shapeColors = sceneData.shapeColors || [];
    var _shapeDimColor = new THREE.Color(sceneData.dimmedNodeColor || "#080808");
    var _shapeCellsMode = (sceneData.layout === "cells");

    function dimAllNodes() {
        for (var i = 0; i < nodeMeshes.length; i++) {
            var m = nodeMeshes[i].material;
            if (_shapeCellsMode) {
                m.color.set("#ffffff");
                m.opacity = 0.15;
            } else {
                m.color.copy(_shapeDimColor);
                if (m.transparent) { m.opacity = 1; m.transparent = false; }
            }
        }
    }
    function hideAllShapeEdges() {
        for (var g = 0; g < shapeEdgeObjs.length; g++) {
            var objs = shapeEdgeObjs[g];
            for (var j = 0; j < objs.length; j++) objs[j].visible = false;
        }
    }
    function revealGroupVisual(gi, col) {
        var idxs = groupNodeIndices[gi] || [];
        for (var i = 0; i < idxs.length; i++) {
            var ix = idxs[i];
            if (ix >= 0 && ix < nodeMeshes.length) {
                var m = nodeMeshes[ix].material;
                m.color.set(col);
                if (_shapeCellsMode) m.opacity = 0.9;
                else if (m.transparent) { m.opacity = 1; m.transparent = false; }
            }
        }
        var objs = shapeEdgeObjs[gi] || [];
        for (var j = 0; j < objs.length; j++) {
            var o = objs[j];
            o.visible = true;
            if (o.userData.klBaseOpacity !== undefined) {
                o.material.opacity = o.userData.klBaseOpacity;
                o.material.depthWrite = true;
            }
        }
    }
''' + trail_js + shape_js


AnimatedCPSShapeFigure = _AnimatedShapeFigureBase
"""Alias for ``_AnimatedShapeFigureBase`` used for CPS shape animations."""

AnimatedLatticeShapeFigure = _AnimatedShapeFigureBase
"""Alias for ``_AnimatedShapeFigureBase`` used for lattice shape animations."""


class ClickPreviewFigure:
    """Static figure wrapper that makes click-to-play actually audible.

    Bare / nodes-only plots have no animated playback controls, but when
    ``.play()`` is called they still expose click-to-play previews.  The
    preview sends ``/s_new <defName>`` to the SuperSonic engine, which
    silently fails unless the SynthDef bytes have been loaded on the
    page — something only the animated figures' script preamble used to
    do.  This wrapper prepends the same session preamble and synthdef
    loader scripts (scoped to the preview's defName) to the static
    figure's HTML.

    Parameters
    ----------
    inner : SvgFigureData or ThreejsLatticeData
        The static figure to display.
    def_name : str, optional
        SynthDef used by the click preview (default ``'kl_tri'``).
    """

    def __init__(self, inner, def_name='kl_tri'):
        self.inner = inner
        self.def_name = def_name or 'kl_tri'

    def __getattr__(self, name):
        return getattr(self.inner, name)

    def to_html(self, **kwargs):
        include_threejs = hasattr(self.inner, 'scene_data')
        cdn_html = build_session_preamble(include_threejs=include_threejs)
        scripts_html = build_scripts_html(
            needed_synthdefs={self.def_name})
        return f'''
{cdn_html}
{scripts_html}
{self.inner.to_html()}
'''
