from __future__ import annotations

from rest_framework.decorators import api_view, throttle_classes
from rest_framework.response import Response

from .heatmap import build_heatmap
from .providers import geocoding
from .serializers import HeatmapRequestSerializer, PlanRequestSerializer
from .services import plan_trip


@api_view(["GET"])
@throttle_classes([])
def health(request):
    return Response({"status": "ok"})


@api_view(["GET"])
def geocode(request):
    q = request.query_params.get("q", "")[:200]
    return Response({"results": geocoding.search(q, limit=6)})


@api_view(["POST"])
def plan(request):
    s = PlanRequestSerializer(data=request.data)
    s.is_valid(raise_exception=True)
    v = s.validated_data
    result = plan_trip(v["origin"], v["destination"], v["departure"], v["load_weight_lb"], float(v["interval_mi"]))
    return Response(result)


@api_view(["POST"])
def heatmap(request):
    s = HeatmapRequestSerializer(data=request.data)
    s.is_valid(raise_exception=True)
    v = s.validated_data
    return Response(build_heatmap(v["paths"], v["departure"], v["load_weight_lb"]))
