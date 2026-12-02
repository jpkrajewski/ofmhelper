# Copyright (C) 2026 jpkrajewski

from pydantic import BaseModel, ConfigDict


class CodeExchange(BaseModel):
    model_config = ConfigDict(frozen=True)

    grant_type: str = "authorization_code"
    code: str
    redirect_uri: str
    code_verifier: str


class DropboxGrant(BaseModel):
    model_config = ConfigDict(frozen=True, extra="ignore")

    refresh_token: str
    account_id: str


class DropboxAccount(BaseModel):
    model_config = ConfigDict(frozen=True)

    account_id: str
    email: str
    name: str
