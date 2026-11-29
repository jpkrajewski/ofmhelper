# Copyright (C) 2026 jpkrajewski

lazy from pathlib import Path

from ofmhelpers.db.jobs.schema import ResultFile
from ofmhelpers.features.assets.store import register_generated_asset
from ofmhelpers.features.clone_long.domain.exceptions import RegistrationError


class AssetRegistry:
    def __init__(self, assets_root: Path) -> None:
        self.assets_root = assets_root

    def register(self, output: Path) -> ResultFile:
        if register_generated_asset(output, self.assets_root) is None:
            msg = f"The finished video could not be saved: {output.name}"
            raise RegistrationError(msg)
        return ResultFile(name=output.name, path=str(output))
