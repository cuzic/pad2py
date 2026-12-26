"""生成側が持つ例外クラスの表(error_tags)が、truestep_actions の実物と一致すること。"""
import importlib
import inspect

from truestep.codegen.pad.error_tags import ACTION_MODULES, KNOWN_ERROR_TAG_REFS
from truestep_actions.errors import PadActionError


def test_error_tag_table_matches_truestep_actions():
    registry: dict[str, list[str]] = {}
    for short_name in ACTION_MODULES:
        module = importlib.import_module(f"truestep_actions.{short_name}")
        for attr_name, obj in vars(module).items():
            if (
                inspect.isclass(obj)
                and issubclass(obj, PadActionError)
                and obj is not PadActionError
                and obj.__module__ == module.__name__
            ):
                registry.setdefault(obj.__name__, []).append(f"{short_name}.{attr_name}")
    assert {name: tuple(refs) for name, refs in registry.items()} == KNOWN_ERROR_TAG_REFS
