"""Find static/style.css, and read rules out of it, for the CSS tests."""
import re
from pathlib import Path

STYLE_CSS = Path(__file__).resolve().parent.parent / "static" / "style.css"


def css_rule(selector):
    """Body of the first rule in style.css whose selector list includes selector, or None."""
    css = re.sub(r"/\*.*?\*/", "", STYLE_CSS.read_text(), flags=re.S)
    for selectors, body in re.findall(r"([^{}]+)\{([^{}]*)\}", css):
        if selector in (" ".join(s.split()) for s in selectors.split(",")):
            return body
    return None
