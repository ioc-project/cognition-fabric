# Copyright 2026 Cisco Systems, Inc. and its affiliates
#
# SPDX-License-Identifier: Apache-2.0

"""Bounded, serializable validation diagnostics for policy and MAS inputs."""

from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.routing import APIRoute


class PolicyRoute(APIRoute):
    """Never reflect invalid policy data into a second JSON encoding failure."""

    def get_route_handler(self):
        handler = super().get_route_handler()

        def display(value):
            return str(value).encode("utf-8", errors="backslashreplace").decode("utf-8")[:512]

        async def validated(request):
            try:
                return await handler(request)
            except RequestValidationError as error:
                # Raw input/ctx may contain NaN, lone surrogates or policy content.
                # Preserve useful field diagnostics without reflecting that data.
                details = [
                    {
                        "type": display(item["type"]),
                        "loc": [part if isinstance(part, int) else display(part) for part in item["loc"]],
                        "msg": display(item["msg"]),
                    }
                    for item in error.errors()
                ]
                return JSONResponse(status_code=422, content={"detail": details})

        return validated
