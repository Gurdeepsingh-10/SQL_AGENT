"""Negotiate precompressed public frontend bundles, never sensitive API data."""
from pathlib import Path
from starlette.staticfiles import StaticFiles
from starlette.responses import FileResponse
from starlette.datastructures import Headers


class CompressedStaticFiles(StaticFiles):
    async def get_response(self, path, scope):
        response = await super().get_response(path, scope)
        if not isinstance(response, FileResponse) or response.status_code != 200:
            return response
        # Starlette normalizes URL paths with the host OS separator.
        relative = Path(path)
        if not relative.parts or relative.parts[0] != "assets" or relative.suffix not in {".js", ".css", ".svg", ".json"}:
            return response
        headers = Headers(scope=scope)
        response.headers["Vary"] = "Accept-Encoding"
        response.headers["Cache-Control"] = "public, max-age=31536000, immutable"
        if "range" in headers:
            return response
        weights = {}
        for item in headers.get("accept-encoding", "").split(","):
            parts = item.strip().lower().split(";")
            try:
                weight = float(parts[1].strip().removeprefix("q=")) if len(parts) > 1 else 1.0
            except ValueError:
                weight = 0
            weights[parts[0]] = weight if 0 <= weight <= 1 else 0
        codecs = sorted((("br", ".br"), ("gzip", ".gz")), key=lambda pair: weights.get(pair[0], weights.get("*", 0)), reverse=True)
        for encoding, extension in codecs:
            candidate = Path(str(response.path) + extension)
            if weights.get(encoding, weights.get("*", 0)) > 0 and candidate.is_file():
                return FileResponse(candidate, media_type=response.media_type,
                                    headers={"Content-Encoding": encoding, "Vary": "Accept-Encoding",
                                             "Cache-Control": "public, max-age=31536000, immutable"})
        return response
