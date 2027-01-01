"""Session credentials are restricted to requests to the embedded service."""
import os
import urllib.request

from PySide6.QtWebEngineCore import QWebEngineUrlRequestInterceptor, QWebEngineUrlRequestInfo

from native_app import companion
from native_app.jingyu import PORT


def loopback(url, port):
    return url.scheme() == "http" and url.host() == "127.0.0.1" and url.port() == port



def local_request(request):
    token = os.environ.get("FUSION_DESKTOP_SESSION")
    if not token:
        return request
    if isinstance(request, str):
        request = urllib.request.Request(request)
    request.add_header("X-Fusion-Session", token)
    return request


class DesktopRequests(QWebEngineUrlRequestInterceptor):
    def interceptRequest(self, info):
        url = info.requestUrl()
        if url.scheme() in ("http", "https"):
            service = int(os.environ["M9_SERVICE_PORT"])
            origin = info.initiator()
            kind = QWebEngineUrlRequestInfo.ResourceType
            stage = companion.STAGE_PORT
            if stage and loopback(url, stage):
                embed = (info.resourceType() == kind.ResourceTypeSubFrame and url.path() == "/pet.html"
                         and loopback(origin, service))
                if not embed and not (loopback(origin, stage) and info.resourceType() != kind.ResourceTypeMainFrame):
                    info.block(True)
                elif companion.STAGE_KEY:
                    info.setHttpHeader(b"X-Vivian-Stage", companion.STAGE_KEY)
            elif stage and loopback(origin, stage):
                info.block(True)
            elif loopback(url, PORT) and PORT != service:
                # A single embedded document and its own resources. Never attach our session.
                embed = (info.resourceType() == kind.ResourceTypeSubFrame and url.path() == "/"
                         and loopback(origin, service))
                if not embed and not (loopback(origin, PORT) and info.resourceType() != kind.ResourceTypeMainFrame):
                    info.block(True)
            elif loopback(url, service) and (origin.isEmpty() or loopback(origin, service)):
                info.setHttpHeader(b"X-Fusion-Session", os.environ["FUSION_DESKTOP_SESSION"].encode())
            else:
                info.block(True)


def install(page):
    if os.environ.get("FUSION_DESKTOP_SESSION"):
        page.desktop_requests = DesktopRequests(page)
        page.setUrlRequestInterceptor(page.desktop_requests)
