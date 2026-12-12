
from aiohttp import web
import re
import math
import logging
import secrets
import mimetypes

from aiohttp.http_exceptions import BadStatusLine

from web import multi_clients, work_loads
from web.exceptions import FIleNotFound, InvalidHash
from web.custom_dl import ByteStreamer
from web.utils import render_page
from info import *


routes = web.RouteTableDef()

class_cache = {}


@routes.get("/favicon.ico")
async def favicon_route_handler(request):
    return web.FileResponse("web/favicon.ico")


@routes.get("/", allow_head=True)
async def root_route_handler(request):
    return web.json_response("TechifyBots")


@routes.get(r"/watch/{path:\S+}", allow_head=True)
async def watch_handler(request: web.Request):
    try:
        path = request.match_info["path"]

        match = re.search(r"^([a-zA-Z0-9_-]{6})(\d+)$", path)

        if match:
            secure_hash = match.group(1)
            file_id = int(match.group(2))
        else:
            id_match = re.search(r"(\d+)(?:/\S+)?", path)

            if not id_match:
                raise web.HTTPNotFound(text="Invalid watch URL")

            file_id = int(id_match.group(1))
            secure_hash = request.rel_url.query.get("hash")

        html = await render_page(file_id, secure_hash)

        return web.Response(
            text=html,
            content_type="text/html"
        )

    except InvalidHash as e:
        raise web.HTTPForbidden(text=e.message)

    except FIleNotFound as e:
        raise web.HTTPNotFound(text=e.message)

    except web.HTTPException:
        raise

    except (AttributeError, BadStatusLine, ConnectionResetError):
        return web.Response(status=400)

    except Exception as e:
        logging.exception("Watch handler error")
        raise web.HTTPInternalServerError(
            text="Unable to open video player"
        )


@routes.get(r"/{path:\S+}", allow_head=True)
async def stream_handler(request: web.Request):
    try:
        path = request.match_info["path"]

        match = re.search(r"^([a-zA-Z0-9_-]{6})(\d+)$", path)

        if match:
            secure_hash = match.group(1)
            file_id = int(match.group(2))

        else:
            id_match = re.search(r"(\d+)(?:/\S+)?", path)

            if not id_match:
                raise web.HTTPNotFound(text="Invalid stream URL")

            file_id = int(id_match.group(1))
            secure_hash = request.rel_url.query.get("hash")

        return await media_streamer(
            request,
            file_id,
            secure_hash
        )

    except InvalidHash as e:
        raise web.HTTPForbidden(text=e.message)

    except FIleNotFound as e:
        raise web.HTTPNotFound(text=e.message)

    except web.HTTPException:
        raise

    except (AttributeError, BadStatusLine, ConnectionResetError):
        return web.Response(status=400)

    except Exception:
        logging.exception("Stream handler error")
        raise web.HTTPInternalServerError(
            text="Video streaming failed"
        )


async def media_streamer(
    request: web.Request,
    id: int,
    secure_hash: str
):
    # Check Telegram clients
    if not multi_clients or not work_loads:
        raise web.HTTPServiceUnavailable(
            text="No Telegram clients available"
        )

    # Select client with lowest workload
    index = min(
        work_loads,
        key=work_loads.get
    )

    faster_client = multi_clients[index]

    if MULTI_CLIENT:
        logging.info(
            "Client %s serving %s",
            index,
            request.remote
        )

    # Get or create ByteStreamer
    if faster_client in class_cache:
        tg_connect = class_cache[faster_client]

    else:
        tg_connect = ByteStreamer(faster_client)
        class_cache[faster_client] = tg_connect

    # Get Telegram file properties
    file_id = await tg_connect.get_file_properties(id)

    # Validate secure hash
    if (
        not secure_hash
        or file_id.unique_id[:6] != secure_hash
    ):
        raise InvalidHash

    file_size = file_id.file_size

    if not file_size:
        raise web.HTTPNotFound(
            text="File is empty or unavailable"
        )

    # Default full-file range
    from_bytes = 0
    until_bytes = file_size - 1
    is_partial = False

    # Handle browser Range requests
    range_header = request.headers.get("Range")

    if range_header:

        match = re.fullmatch(
            r"bytes=(\d*)-(\d*)",
            range_header.strip()
        )

        if not match:
            raise web.HTTPRequestRangeNotSatisfiable(
                headers={
                    "Content-Range": f"bytes */{file_size}"
                }
            )

        start, end = match.groups()

        # Suffix range: bytes=-500
        if not start:

            suffix_length = int(end or 0)

            if suffix_length <= 0:
                raise web.HTTPRequestRangeNotSatisfiable(
                    headers={
                        "Content-Range": f"bytes */{file_size}"
                    }
                )

            from_bytes = max(
                0,
                file_size - suffix_length
            )

        else:

            from_bytes = int(start)

            until_bytes = (
                int(end)
                if end
                else file_size - 1
            )

        if (
            from_bytes >= file_size
            or until_bytes < from_bytes
        ):
            raise web.HTTPRequestRangeNotSatisfiable(
                headers={
                    "Content-Range": f"bytes */{file_size}"
                }
            )

        until_bytes = min(
            until_bytes,
            file_size - 1
        )

        is_partial = True

    # Telegram chunk configuration
    chunk_size = 1024 * 1024

    offset = (
        from_bytes // chunk_size
    ) * chunk_size

    first_part_cut = from_bytes - offset

    last_part_cut = (
        until_bytes % chunk_size
    ) + 1

    req_length = (
        until_bytes - from_bytes + 1
    )

    part_count = (
        math.ceil(
            (until_bytes + 1) / chunk_size
        )
        - (offset // chunk_size)
    )

    # Generate Telegram file stream
    body = tg_connect.yield_file(
        file_id,
        index,
        offset,
        first_part_cut,
        last_part_cut,
        part_count,
        chunk_size
    )

    # Determine MIME type
    file_name = (
        file_id.file_name
        or f"{secrets.token_hex(4)}.mp4"
    )

    mime_type = file_id.mime_type

    if not mime_type:
        mime_type = mimetypes.guess_type(
            file_name
        )[0]

    if not mime_type:
        mime_type = "application/octet-stream"

    # Response headers
    headers = {
        "Content-Type": mime_type,
        "Content-Length": str(req_length),
        "Content-Disposition": (
            f'inline; filename="{file_name}"'
        ),
        "Accept-Ranges": "bytes",
        "Access-Control-Allow-Origin": "*",
        "Access-Control-Allow-Methods": (
            "GET, HEAD, OPTIONS"
        ),
        "Access-Control-Allow-Headers": (
            "Range, Content-Type"
        ),
        "Access-Control-Expose-Headers": (
            "Content-Length, Content-Range, "
            "Accept-Ranges"
        ),
    }

    status = 206 if is_partial else 200

    if is_partial:
        headers["Content-Range"] = (
            f"bytes {from_bytes}-{until_bytes}/{file_size}"
        )

    # StreamResponse supports async generators
    response = web.StreamResponse(
        status=status,
        headers=headers
    )

    await response.prepare(request)

    # HEAD request: send headers only
    if request.method != "HEAD":

        async for chunk in body:

            if not chunk:
                continue

            await response.write(chunk)

    await response.write_eof()

    return response
