# Copyright (C) 2026 jpkrajewski

from pydantic import BaseModel


class VmafMean(BaseModel):
    mean: float


class VmafPooled(BaseModel):
    vmaf: VmafMean


class VmafLog(BaseModel):
    pooled_metrics: VmafPooled
