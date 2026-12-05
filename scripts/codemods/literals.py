# Copyright (C) 2026 jpkrajewski

import libcst as cst

NUMBERS = {"int", "float"}
SEQUENCE_ANNOTATIONS = {
    cst.Tuple: "tuple[{}, ...]",
    cst.List: "list[{}]",
    cst.Set: "set[{}]",
}


def joined(types: list[str]) -> str | None:
    unique = set(types)
    if len(unique) == 1:
        return types[0]
    if unique == NUMBERS:
        return "float"
    return None


def string_type(node: cst.BaseExpression) -> str | None:
    if isinstance(node, cst.SimpleString):
        return "bytes" if "b" in node.prefix.lower() else "str"
    if isinstance(node, cst.ConcatenatedString):
        left = string_type(node.left)
        right = string_type(node.right)
        return left if left == right else None
    return None


def binary_number_type(node: cst.BinaryOperation, known: dict[str, str]) -> str | None:
    left = number_type(node.left, known)
    right = number_type(node.right, known)
    if left is None or right is None:
        return None
    if isinstance(node.operator, cst.Divide) or "float" in {left, right}:
        return "float"
    return "int"


def number_type(node: cst.BaseExpression, known: dict[str, str]) -> str | None:
    if isinstance(node, cst.Integer | cst.Float):
        return "int" if isinstance(node, cst.Integer) else "float"
    if isinstance(node, cst.UnaryOperation) and isinstance(
        node.operator,
        cst.Minus | cst.Plus,
    ):
        return number_type(node.expression, known)
    if isinstance(node, cst.Name) and known.get(node.value) in NUMBERS:
        return known[node.value]
    if isinstance(node, cst.BinaryOperation):
        return binary_number_type(node, known)
    return None


def regex_type(node: cst.Call) -> str | None:
    function = node.func
    if not (isinstance(function, cst.Attribute) and function.attr.value == "compile"):
        return None
    if not (isinstance(function.value, cst.Name) and function.value.value == "re"):
        return None
    if not node.args or string_type(node.args[0].value) != "str":
        return None
    for flag in node.args[1:]:
        if "re." not in cst.Module([]).code_for_node(flag.value):
            return None
    return "re.Pattern[str]"


def call_type(node: cst.Call, known: dict[str, str]) -> str | None:
    if regex_type(node) is not None:
        return "re.Pattern[str]"
    function = node.func
    if not (
        isinstance(function, cst.Name)
        and function.value == "frozenset"
        and len(node.args) == 1
    ):
        return None
    inner = annotation_of(node.args[0].value, known)
    if inner is None or not inner.startswith(("set[", "tuple[", "list[")):
        return None
    element = inner[inner.index("[") + 1 : inner.rindex("]")].removesuffix(", ...")
    return f"frozenset[{element}]"


def sequence_type(node: cst.BaseExpression, known: dict[str, str]) -> str | None:
    for kind, template in SEQUENCE_ANNOTATIONS.items():
        if isinstance(node, kind):
            types: list[str] = []
            for element in node.elements:
                if not isinstance(element, cst.Element):
                    return None
                element_type = annotation_of(element.value, known)
                if element_type is None:
                    return None
                types.append(element_type)
            element_type = joined(types) if types else None
            return template.format(element_type) if element_type else None
    return None


def dict_type(node: cst.Dict, known: dict[str, str]) -> str | None:
    keys: list[str] = []
    values: list[str] = []
    for element in node.elements:
        if not isinstance(element, cst.DictElement):
            return None
        key_type = annotation_of(element.key, known)
        value_type = annotation_of(element.value, known)
        if key_type is None or value_type is None:
            return None
        keys.append(key_type)
        values.append(value_type)
    key = joined(keys) if keys else None
    value = joined(values) if values else None
    if key is None or value is None:
        return None
    return f"dict[{key}, {value}]"


def annotation_of(node: cst.BaseExpression, known: dict[str, str]) -> str | None:
    text = string_type(node) or number_type(node, known)
    if text is not None:
        return text
    if isinstance(node, cst.Name) and node.value in {"True", "False"}:
        return "bool"
    if isinstance(node, cst.Name) and node.value in known:
        return known[node.value]
    if isinstance(node, cst.Call):
        return call_type(node, known)
    if isinstance(node, cst.Dict):
        return dict_type(node, known)
    return sequence_type(node, known)
