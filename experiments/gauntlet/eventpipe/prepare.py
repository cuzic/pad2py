"""Generate a Gauntlet plan for the instrumented WinForms fixture."""
import argparse
import json
from pathlib import Path
import re

from dump_daemon.pad2py_cli import convert


def prepare_source(source: str, value: str) -> str:
    if not re.fullmatch(r"[A-Za-z]+", value):
        raise ValueError("Use an ASCII fixture name")
    steps, repository_json = source.split("\n{", 1)
    original_value = "TextToSend: $'''Yamada'''"
    if steps.count(original_value) != 1:
        raise ValueError("Expected one Designer fixture input to replace")
    steps = steps.replace(original_value, f"TextToSend: $'''{value}'''")
    outer = json.loads("{" + repository_json)
    symbol = next(symbol for symbol in outer["ControlRepositorySymbols"] if symbol["Name"] == "appmask")
    repository = json.loads(symbol["Repository"])
    screen, = repository["Screens"]
    by_name = {control["Name"]: control for control in screen["Controls"]}
    for target, automation_id in (("Name field", "txtName"), ("Save button", "savePanel")):
        stage = by_name[target]["Selectors"][0]["Elements"][0]
        attribute, = stage["Attributes"]
        if attribute["Name"] != "Class":
            raise ValueError("Expected the class-based Designer fixture")
        attribute.update(Name="Id", Value=automation_id)
    symbol["Repository"] = json.dumps(repository, ensure_ascii=False)
    return steps + "\n" + json.dumps(outer, ensure_ascii=False)


def prepare(source: str, value: str) -> str:
    return convert(prepare_source(source, value), experimental_fcis=True)


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("source", type=Path)
    cli.add_argument("value")
    cli.add_argument("output", type=Path)
    cli.add_argument("--designer-source", action="store_true", help="Write PAD clipboard source instead of Python")
    args = cli.parse_args()
    render = prepare_source if args.designer_source else prepare
    args.output.write_text(render(args.source.read_text(encoding="utf-8-sig"), args.value), encoding="utf-8")


if __name__ == "__main__":
    main()
