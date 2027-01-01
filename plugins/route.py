from aiohttp import web
import asyncio
import re
import math
import logging
import secrets
import mimetypes
from aiohttp.http_exceptions import BadStatusLine
from dreamxbotz.Bot import multi_clients, work_loads
from dreamxbotz.server.exceptions import FIleNotFound, InvalidHash
from dreamxbotz.util.custom_dl import ByteStreamer
from dreamxbotz.util.render_template import render_page
from info import *


routes = web.RouteTableDef()


@routes.get("/favicon.ico")
async def favicon_route_handler(request):
    return web.FileResponse('dreamxbotz/template/favicon.ico')


@routes.get("/", allow_head=True)
async def root_route_handler(request):
    return web.json_response("dreamxbotz")


@routes.get(r"/watch/{path:\S+}", allow_head=True)
async def watch_handler(request: web.Request):
    try:
        path = request.match_info["path"]
        match = re.search(r"^([a-zA-Z0-9_-]{6})(\d+)$", path)
        if match:
            secure_hash = match.group(1)
            id = int(match.group(2))
        else:
            id_match = re.search(r"(\d+)(?:/\S+)?", path)
            if not id_match:
                raise web.HTTPNotFound(text="Not found")
            id = int(id_match.group(1))
            secure_hash = request.rel_url.query.get("hash")

        return web.Response(
            text=await render_page(id, secure_hash),
            content_type="text/html"
        )
    except InvalidHash as e:
        raise web.HTTPForbidden(text=e.message)
    except FIleNotFound as e:
        raise web.HTTPNotFound(text=e.message)
    except web.HTTPNotFound:
        raise
    except (AttributeError, BadStatusLine, ConnectionResetError):
        pass
    except Exception as e:
        logging.critical(e.with_traceback(None))
        raise web.HTTPInternalServerError(text=str(e))


@routes.get(r"/{path:\S+}", allow_head=True)
async def stream_handler(request: web.Request):
    try:
        path = request.match_info["path"]
        match = re.search(r"^([a-zA-Z0-9_-]{6})(\d+)$", path)
        if match:
            secure_hash = match.group(1)
            id = int(match.group(2))
        else:
            id_match = re.search(r"(\d+)(?:/\S+)?", path)
            if not id_match:
                raise web.HTTPNotFound(text="Not found")
            id = int(id_match.group(1))
            secure_hash = request.rel_url.query.get("hash")

        return await media_streamer(request, id, secure_hash)
    except InvalidHash as e:
        raise web.HTTPForbidden(text=e.message)
    except FIleNotFound as e:
        raise web.HTTPNotFound(text=e.message)
    except web.HTTPNotFound:
        raise
    except (AttributeError, BadStatusLine, ConnectionResetError):
        pass
    except Exception as e:
        logging.critical(e.with_traceback(None))
        raise web.HTTPInternalServerError(text=str(e))


class_cache = {}


async def media_streamer(request: web.Request, id: int, secure_hash: str):
    index = min(work_loads, key=work_loads.get)
    faster_client = multi_clients[index]

    if MULTI_CLIENT:
        logging.info("Client %s is now serving %s", index, request.remote)

    if faster_client in class_cache:
        tg_connect = class_cache[faster_client]
    else:
        tg_connect = ByteStreamer(faster_client)
        class_cache[faster_client] = tg_connect

    file_id = await tg_connect.get_file_properties(id)

    if not secure_hash or file_id.unique_id[:6] != secure_hash:
        logging.debug("Invalid hash for message with ID %s", id)
        raise InvalidHash

    file_size = file_id.file_size
    range_header = request.headers.get("Range")
    status = 200

    if range_header:
        match = re.fullmatch(r"bytes=(\d*)-(\d*)", range_header.strip())
        if not match or "," in range_header or file_size <= 0:
            return web.Response(
                status=416,
                text="416: Range not satisfiable",
                headers={"Content-Range": f"bytes */{file_size}"},
            )

        first, last = match.groups()
        if not first and not last:
            return web.Response(
                status=416,
                text="416: Range not satisfiable",
                headers={"Content-Range": f"bytes */{file_size}"},
            )
        if not first:
            suffix_length = int(last)
            if suffix_length <= 0:
                return web.Response(
                    status=416,
                    text="416: Range not satisfiable",
                    headers={"Content-Range": f"bytes */{file_size}"},
                )
            from_bytes = max(file_size - suffix_length, 0)
            until_bytes = file_size - 1
        else:
            from_bytes = int(first)
            until_bytes = int(last) if last else file_size - 1

        if from_bytes >= file_size or from_bytes < 0 or until_bytes < from_bytes:
            return web.Response(
                status=416,
                text="416: Range not satisfiable",
                headers={"Content-Range": f"bytes */{file_size}"},
            )

        until_bytes = min(until_bytes, file_size - 1)
        status = 206
    else:
        from_bytes = 0
        until_bytes = file_size - 1

    chunk_size = 1024 * 1024
    offset = from_bytes - (from_bytes % chunk_size)
    first_part_cut = from_bytes - offset
    last_part_cut = until_bytes % chunk_size + 1
    req_length = until_bytes - from_bytes + 1
    part_count = math.ceil((until_bytes + 1) / chunk_size) - (offset // chunk_size)

    message = await faster_client.get_messages(BIN_CHANNEL, id)
    if not message:
        raise FIleNotFound

    body = tg_connect.yield_file(
        message, index, offset, first_part_cut, last_part_cut, part_count, chunk_size
    )

    mime_type = file_id.mime_type
    file_name = file_id.file_name

    if mime_type:
        if not file_name:
            try:
                file_name = f"{secrets.token_hex(2)}.{mime_type.split('/')[1]}"
            except (IndexError, AttributeError):
                file_name = f"{secrets.token_hex(2)}.unknown"
    else:
        mime_type = mimetypes.guess_type(file_name)[0] if file_name else None
        mime_type = mime_type or "application/octet-stream"
        if not file_name:
            file_name = f"{secrets.token_hex(2)}.unknown"

    resp_headers = {
        "Content-Type": mime_type,
        "Content-Length": str(req_length),
        "Content-Disposition": f'inline; filename="{file_name}"',
        "Accept-Ranges": "bytes",
        "Access-Control-Allow-Origin": "*",
        "Access-Control-Allow-Methods": "GET, HEAD, OPTIONS",
        "Access-Control-Allow-Headers": "Range, Content-Type",
        "Access-Control-Expose-Headers": "Content-Length, Content-Range, Accept-Ranges",
    }
    if status == 206:
        resp_headers["Content-Range"] = f"bytes {from_bytes}-{until_bytes}/{file_size}"

    response = web.StreamResponse(status=status, headers=resp_headers)
    await response.prepare(request)

    if request.method == "HEAD":
        await response.write_eof()
        return response

    try:
        async for chunk in body:
            if chunk:
                await response.write(chunk)
        await response.write_eof()
    except (ConnectionResetError, BrokenPipeError, asyncio.CancelledError):
        raise
    except Exception:
        logging.exception("Video stream failed for message ID %s", id)
        response.force_close()
        raise

    return response
