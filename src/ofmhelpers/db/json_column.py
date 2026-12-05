# Copyright (C) 2026 jpkrajewski

from typing import TypeForm, override

from pydantic import JsonValue, TypeAdapter
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.types import TypeDecorator
lazy from sqlalchemy.engine import Dialect


class PydanticJSONB[ValueT](TypeDecorator[ValueT]):
    impl = JSONB
    cache_ok = True
    should_evaluate_none = True

    def __init__(self, value_type: TypeForm[ValueT]) -> None:
        super().__init__()
        self.value_type = value_type
        self.adapter: TypeAdapter[ValueT] = TypeAdapter(value_type)

    @override
    def process_bind_param(self, value: ValueT | None, dialect: Dialect) -> JsonValue:
        if value is None:
            return None
        stored: JsonValue = self.adapter.dump_python(
            self.adapter.validate_python(value),
            mode="json",
        )
        return stored

    @override
    def process_result_value(self, value: JsonValue, dialect: Dialect) -> ValueT | None:
        if value is None:
            return None
        return self.adapter.validate_python(value)
