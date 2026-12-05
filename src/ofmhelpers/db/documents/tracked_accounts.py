# Copyright (C) 2026 jpkrajewski

from pydantic import BaseModel


class AccountProfile(BaseModel):
    handle: str
    account_id: str = ""
    display_name: str = ""
    followers: int
    followers_hidden: bool = False
    following: int | None = None
    is_private: bool = False
    is_verified: bool = False
    avatar_url: str = ""


class AccountMetrics(BaseModel):
    followers: int
    following: int | None = None
    posts_scanned: int = 0
    views_scanned: int = 0
    hidden_posts: int = 0
    limited: bool = False
    source: str = ""
