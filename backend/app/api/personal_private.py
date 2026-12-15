"""Shared privacy and request-size policy for explicit Personal workbench actions."""
from fastapi import HTTPException, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.routing import APIRoute
from starlette.exceptions import HTTPException as StarletteHTTPException


class PrivateRoute(APIRoute):
    def body_limit(self) -> int:
        return 128 * 1024

    def get_route_handler(self):
        handle = super().get_route_handler()
        limit = self.body_limit()

        async def private(request: Request) -> Response:
            received = 0

            async def bounded_receive():
                nonlocal received
                message = await request.receive()
                received += len(message.get("body", b""))
                if received > limit:
                    raise HTTPException(413, "Слишком большой запрос.")
                return message

            try:
                # Reject oversized declared lengths early. Always enforce actual bytes,
                # including chunked requests with a missing or misleading Content-Length.
                length = request.headers.get("content-length")
                if length is not None and (len(length) > 12 or not length.isdecimal() or int(length) > limit):
                    raise HTTPException(413, "Слишком большой запрос.")
                response = await handle(Request(request.scope, receive=bounded_receive))
            except RequestValidationError:
                # FastAPI's validation details may include a whole photo or transcript.
                response = JSONResponse({"detail": "Проверьте поля запроса."}, status_code=422)
            except StarletteHTTPException as exc:
                response = JSONResponse({"detail": exc.detail}, status_code=exc.status_code, headers=exc.headers)
            response.headers["Cache-Control"] = "private, no-store"
            return response

        return private
