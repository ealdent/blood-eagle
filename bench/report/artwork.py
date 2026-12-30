"""Inline the repository's static view artwork in the offline report."""
from pathlib import Path
import re

VIEWS = Path(__file__).resolve().parents[2] / "pkg/views"


def svg(source, **bindings):
    drawing = re.search(r"<svg\b.*?</svg>", source, re.S)[0]
    for key, value in bindings.items():
        drawing = drawing.replace("$" + key, value)
    if "$" in drawing:
        raise ValueError("Missing binding in illustration")
    return drawing


def artwork(template):
    eagle = (VIEWS / "eagle.blood").read_text()
    voyage = (VIEWS / "voyage.blood").read_text()
    icons = (VIEWS / "icons.blood").read_text()
    dividers = (VIEWS / "dividers.blood").read_text()
    # Only the static sunrise. Other skies in this template use HTTP status codes.
    sun = re.search(r'\.Sunrise => landscape\("", "([^"]+)"', voyage)[1]
    horizon = svg(voyage, thunder="none", calm="inline", left="", centre=sun, right="")
    base, iron = re.findall(r"<style[^>]*>(.*?)</style>", eagle, re.S)
    palette = base.strip() + "\n" + iron.strip().replace(":root", ':root[data-theme="iron"]')
    template = template.replace("/*PALETTE*/", palette)
    template = template.replace("<!--MARK-->", svg(eagle)).replace("<!--VOYAGE-->", horizon)
    template = template.replace("<!--WINGS-->", svg(dividers.split(".Wings =>")[1]))

    def icon(match):
        name = match[1]
        line, accent = re.search(r'\.' + name + r' => \("([^"]+)", "([^"]+)"\)', icons).groups()
        return svg(icons, line=line, accent=accent)

    return re.sub(r"<!--ICON:(\w+)-->", icon, template)
