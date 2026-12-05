# Copyright (C) 2026 jpkrajewski

import requests


class ChatSourceError(Exception): ...


class CookieFileError(ValueError): ...


class NotPublicError(requests.RequestException): ...
