# Copyright (C) 2026 jpkrajewski


class PhotosError(Exception): ...


class StillError(PhotosError, RuntimeError): ...
