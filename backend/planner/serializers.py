from __future__ import annotations

from datetime import timedelta

from django.utils import timezone
from rest_framework import serializers

MAX_LOAD_LB = 150_000  # well above the 80,000 lb US federal gross limit (oversize permits)
FORECAST_DAYS = 14


class PlaceField(serializers.Field):
    """Free text ("Dallas, TX", "32.7,-96.8") or {"lat", "lng", "label"?}."""

    def to_internal_value(self, data):
        if isinstance(data, dict):
            try:
                lat, lng = float(data["lat"]), float(data["lng"])
            except (KeyError, TypeError, ValueError):
                raise serializers.ValidationError("Use {'lat': .., 'lng': ..} or a place name.")
            if not (-90 <= lat <= 90 and -180 <= lng <= 180):
                raise serializers.ValidationError("Coordinates are out of range.")
            return {"lat": lat, "lng": lng, "label": str(data.get("label") or "")[:200]}
        if isinstance(data, str) and 2 <= len(data.strip()) <= 200:
            return data.strip()
        raise serializers.ValidationError("Enter a place name (2–200 characters) or coordinates.")

    def to_representation(self, value):
        return value


class PlanRequestSerializer(serializers.Serializer):
    origin = PlaceField()
    destination = PlaceField()
    departure = serializers.DateTimeField(required=False)
    load_weight_lb = serializers.FloatField(min_value=1, max_value=MAX_LOAD_LB)
    interval_mi = serializers.ChoiceField(choices=[10, 25, 50], default=25)

    def validate_departure(self, value):
        now = timezone.now()
        if value < now - timedelta(hours=1):
            raise serializers.ValidationError("Departure can't be in the past.")
        if value > now + timedelta(days=FORECAST_DAYS):
            raise serializers.ValidationError(f"Departure must be within {FORECAST_DAYS} days (forecast horizon).")
        return value

    def validate(self, attrs):
        attrs.setdefault("departure", timezone.now())
        return attrs


class HeatmapRequestSerializer(serializers.Serializer):
    paths = serializers.ListField(
        child=serializers.ListField(child=serializers.ListField(child=serializers.FloatField(), min_length=2, max_length=4), min_length=1, max_length=5000),
        min_length=1,
        max_length=5,
    )
    departure = serializers.DateTimeField()
    load_weight_lb = serializers.FloatField(min_value=1, max_value=MAX_LOAD_LB)

    def validate_paths(self, value):
        out = []
        for path in value:
            pts = []
            for p in path:
                lat, lng = p[0], p[1]
                if not (-90 <= lat <= 90 and -180 <= lng <= 180):
                    raise serializers.ValidationError("Coordinates are out of range.")
                pts.append((lat, lng))
            out.append(pts)
        return out
