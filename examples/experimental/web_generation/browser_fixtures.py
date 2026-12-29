"""Original fixed-step test fixtures, not Desert Rover or a game generator."""

HTML = b"""<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<link rel="stylesheet" href="styles.css"><link rel="icon" href="data:,">
<title>Experimental rover fixture</title></head><body>
<main><div id="arena"><div id="rover" aria-label="rover"></div></div>
<p>Score: <output id="score">0</output></p>
<button id="move">Move</button><button id="pause">Pause</button>
<button id="restart">Restart</button></main><script src="app.js"></script>
</body></html>"""
CSS = b"""body { margin: 0; font: 18px sans-serif; touch-action: manipulation; }
main { padding: 10px; } #arena { height: 70px; position: relative; }
#rover { width: 20px; height: 20px; background: orange;
position: absolute; top: 10px; left: 0; }
button { min-width: 80px; min-height: 48px; margin: 4px; }"""
JS = """let x = 0, score = 0, paused = false;
const rover = document.querySelector('#rover');
const out = document.querySelector('#score');
const pause = document.querySelector('#pause');
function render() {
    rover.style.left = x + 'px';
    out.textContent = String(score);
}
document.querySelector('#move').addEventListener('pointerdown', (e) => {
    if (e.pointerType !== 'touch') return;
    if (paused) return;
    x += 10; score += 1; render();
});
pause.addEventListener('pointerdown', () => {
    paused = !paused;
    pause.textContent = paused ? 'Resume' : 'Pause';
});
document.querySelector('#restart').addEventListener('pointerdown', () => {
    x = 0; score = 0; paused = false;
    pause.textContent = 'Pause'; render();
});
render();
"""
CASES = {
    "good": ("", ""),
    "ignored_input": ("x += 10; score += 1; render();", "return;"),
    "incorrect_score": ("score += 1", "score += 2"),
    "ineffective_pause": ("if (paused) return;", ""),
    "js_error": ("x += 10; score += 1; render();", "throw Error('fixture');"),
    "external_request": (
        "x += 10; score += 1; render();",
        "x += 10; score += 1; render(); fetch('http://192.0.2.1/blocked').catch(()=>{});",
    ),
    "hang": ("x += 10; score += 1; render();", "while (true) {}"),
}


def fixture(case):
    old, new = CASES[case]
    js = JS if not old else JS.replace(old, new, 1)
    return {
        "index.html": HTML,
        "styles.css": CSS,
        "app.js": js.encode("utf-8"),
        "README.md": b"Original deterministic SG-001.2b test fixture only.",
    }
