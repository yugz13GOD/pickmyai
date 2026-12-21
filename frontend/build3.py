"""Build the website: python3 frontend/build3.py (or: make site)

Writes frontend/index.html and the copy the app serves, backend/app/static/index.html.
"""
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
SERVED = HERE.parent / "backend" / "app" / "static" / "index.html"


def read(name):
    return (HERE / name).read_bytes().decode("utf-8")


top='<div class="top"><div><button class="brand" data-go="home">(PICKMY_AI)</button><span class="ver">[ v2.0 ]</span></div><nav aria-label="Main"><button data-go="home">home</button><button data-go="start">get started</button><button data-go="compare">compare</button><button data-go="compare" data-agents="1">agents</button></nav></div>'
unis = json.dumps(read("unis.txt")).replace("</", "<\\/")
parts = {
    "__CAMPUS__": read("campus.js").replace("__UNIS__", unis),
    "__DATA__": read("plans.json"),
    "__ENGINE__": read("engine_core.js"),
    "__PARSE__": read("parse.js"),
    "__FIBER__": read("fiber.js"),
    "__IRIS__": read("iris.js"),
    "__TOP__": top,
}
page = read("template3.html")
for key, value in parts.items():
    page = page.replace(key, value)
for out in (HERE / "index.html", SERVED):
    out.write_bytes(page.encode("utf-8"))
    print(f"wrote {out} ({len(page):,} characters)")
