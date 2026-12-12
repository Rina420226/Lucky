from aiohttp import web
import re
import logging
import secrets
import mimetypes
import urllib.parse
from aiohttp.http_exceptions import BadStatusLine
from web import multi_clients, work_loads
from web.exceptions import FIleNotFound, InvalidHash
from web.custom_dl import ByteStreamer
from web.security import verify_stream_query
from web.utils import render_page
from info import *

routes = web.RouteTableDef()

CHUNK_SIZE = 1024 * 1024
_PATH_RE = re.compile(r"^(\d+)(?:/.*)?$")
_RANGE_RE = re.compile(r"^bytes=(\d*)-(\d*)$")


def _parse_path(path: str, query) -> int:
    """Return the message id after verifying the signed link, or raise."""
    m = _PATH_RE.match(path)
    if not m:
        raise web.HTTPNotFound(text="Not found")
    msg_id = int(m.group(1))
    if not verify_stream_query(msg_id, query.get("hash"), query.get("exp")):
        raise InvalidHash
    return msg_id


def _cors_headers() -> dict:
    # Same-origin by default; set CORS_ORIGIN only if another site must embed the stream.
    if not CORS_ORIGIN:
        return {}
    return {
        "Access-Control-Allow-Origin": CORS_ORIGIN,
        "Access-Control-Allow-Methods": "GET, HEAD, OPTIONS",
        "Access-Control-Allow-Headers": "Range, Content-Type",
        "Access-Control-Expose-Headers": "Content-Length, Content-Range, Accept-Ranges",
        "Vary": "Origin",
    }


@routes.get("/favicon.ico")
async def favicon_route_handler(request):
    return web.FileResponse('web/favicon.ico')


@routes.get("/", allow_head=True)
async def root_route_handler(request):
    return web.json_response("TechifyBots")


@routes.get(r"/watch/{path:\S+}", allow_head=True)
async def watch_handler(request: web.Request):
    try:
        msg_id = _parse_path(request.match_info["path"], request.rel_url.query)
        html = await render_page(msg_id, request.rel_url.query.get("hash"), request.rel_url.query.get("exp"))
        return web.Response(text=html, content_type='text/html')
    except InvalidHash as e:
        raise web.HTTPForbidden(text=e.message)
    except FIleNotFound as e:
        raise web.HTTPNotFound(text=e.message)
    except web.HTTPException:
        raise
    except (AttributeError, BadStatusLine, ConnectionResetError):
        raise web.HTTPBadRequest(text="Bad request")
    except Exception:
        logging.exception("watch_handler failed")
        raise web.HTTPInternalServerError(text="Internal server error")


@routes.get(r"/{path:\S+}", allow_head=True)
async def stream_handler(request: web.Request):
    try:
        msg_id = _parse_path(request.match_info["path"], request.rel_url.query)
        return await media_streamer(request, msg_id)
    except InvalidHash as e:
        raise web.HTTPForbidden(text=e.message)
    except FIleNotFound as e:
        raise web.HTTPNotFound(text=e.message)
    except web.HTTPException:
        raise
    except (AttributeError, BadStatusLine, ConnectionResetError):
        raise web.HTTPBadRequest(text="Bad request")
    except Exception:
        logging.exception("stream_handler failed")
        raise web.HTTPInternalServerError(text="Internal server error")


class_cache = {}


def _parse_range(header: str, file_size: int):
    """Return (from, until) inclusive, None for 'no/invalid range', or False if unsatisfiable."""
    if not header:
        return None
    m = _RANGE_RE.match(header.strip())
    if not m:
        return None  # malformed or multi-range: ignore and serve the whole file
    start_s, end_s = m.groups()
    if not start_s and not end_s:
        return None
    if not start_s:  # suffix range: last N bytes
        length = int(end_s)
        if length == 0:
            return False
        return max(file_size - length, 0), file_size - 1
    start = int(start_s)
    end = int(end_s) if end_s else file_size - 1
    end = min(end, file_size - 1)
    if start >= file_size or end < start:
        return False
    return start, end


async def media_streamer(request: web.Request, id: int):
    index = min(work_loads, key=work_loads.get)
    faster_client = multi_clients[index]

    if len(multi_clients) > 1:
        logging.info(f"Client {index} is now serving {request.remote}")

    tg_connect = class_cache.get(faster_client)
    if tg_connect is None:
        tg_connect = ByteStreamer(faster_client)
        class_cache[faster_client] = tg_connect
    file_id = await tg_connect.get_file_properties(id)

    file_size = file_id.file_size
    rng = _parse_range(request.headers.get("Range", ""), file_size)
    if rng is False:
        return web.Response(
            status=416,
            text="416: Range not satisfiable",
            headers={"Content-Range": f"bytes */{file_size}"},
        )
    is_partial = rng is not None
    from_bytes, until_bytes = rng if is_partial else (0, file_size - 1)

    offset = from_bytes - (from_bytes % CHUNK_SIZE)
    first_part_cut = from_bytes - offset
    last_part_cut = until_bytes % CHUNK_SIZE + 1
    req_length = until_bytes - from_bytes + 1
    part_count = (until_bytes // CHUNK_SIZE) - (offset // CHUNK_SIZE) + 1

    mime_type = file_id.mime_type
    file_name = file_id.file_name
    if not mime_type:
        mime_type = (mimetypes.guess_type(file_name)[0] if file_name else None) or "application/octet-stream"
    if not file_name:
        ext = mime_type.split("/")[-1] if "/" in mime_type else "bin"
        file_name = f"{secrets.token_hex(2)}.{ext}"

    headers = {
        "Content-Type": mime_type,
        "Content-Length": str(req_length),
        # RFC 5987 encoding keeps quotes/newlines in file names from breaking the header
        "Content-Disposition": f"inline; filename*=UTF-8''{urllib.parse.quote(file_name, safe='')}",
        "Accept-Ranges": "bytes",
        "X-Content-Type-Options": "nosniff",
        "Cache-Control": "private, max-age=3600",
        **_cors_headers(),
    }
    if is_partial:
        headers["Content-Range"] = f"bytes {from_bytes}-{until_bytes}/{file_size}"

    if request.method == "HEAD":
        return web.Response(status=206 if is_partial else 200, headers=headers)

    body = tg_connect.yield_file(
        file_id, index, offset, first_part_cut, last_part_cut, part_count, CHUNK_SIZE
    )
    return web.Response(status=206 if is_partial else 200, body=body, headers=headers)
