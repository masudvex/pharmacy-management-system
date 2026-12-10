from django.http import HttpResponse
from rest_framework.decorators import api_view
from rest_framework.exceptions import NotFound, PermissionDenied
from rest_framework.response import Response

from apps.core.exceptions import BusinessError

from . import exporters, queries


def _allowed(user, roles):
    return user.is_superuser or user.role in roles


@api_view(["GET"])
def report_list(request):
    return Response([{"slug": s, "title": t} for s, (_f, roles, t) in queries.REPORTS.items() if _allowed(request.user, roles)])


@api_view(["GET"])
def report(request, slug):
    """GET /reports/<slug>/?from=2026-12-01&to=2026-12-31&branch=3&format=json|xlsx|pdf|csv"""
    if slug not in queries.REPORTS:
        raise NotFound("No such report.")
    fn, roles, _t = queries.REPORTS[slug]
    if not _allowed(request.user, roles):
        raise PermissionDenied("Your role cannot open this report.")
    data = fn(request.user, request.query_params)
    fmt = request.query_params.get("format", "json")
    if fmt == "json":
        return Response(data)
    if fmt not in exporters.CONTENT:
        raise BusinessError("format must be json, xlsx, pdf or csv.")
    ctype, build = exporters.CONTENT[fmt]
    body = build(data, request.user.get_username()) if fmt == "pdf" else build(data)
    resp = HttpResponse(body, content_type=ctype)
    resp["Content-Disposition"] = f'attachment; filename="{slug}.{fmt}"'
    return resp


@api_view(["GET"])
def overview(request):
    if not _allowed(request.user, ("OWNER", "MANAGER_HO", "ACCOUNTANT", "BRANCH_MANAGER")):
        raise PermissionDenied("Your role cannot open the overview.")
    return Response(queries.overview(request.user, request.query_params))
