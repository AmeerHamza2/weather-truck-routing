export type Level = 0 | 1 | 2 | 3 | 4;

export interface Place {
  label: string;
  lat: number;
  lng: number;
}

export interface Weather {
  wind_mph: number;
  gust_mph: number;
  temp_f: number;
  rain_in_hr: number;
  snow_in_hr: number;
  weather_code: number;
  forecast_hour: number;
}

export interface Checkpoint {
  index: number;
  mile: number;
  lat: number;
  lng: number;
  eta: string;
  elapsed_s: number;
  weather: Weather | null;
  level: Level | null;
  level_label: string;
  factors: { wind?: number; rain?: number; snow?: number };
  reasons: string[];
}

export interface Segment {
  from_mile: number;
  to_mile: number;
  level: Level | null;
  coords: [number, number][];
}

export interface MilesByLevel {
  low: number;
  moderate: number;
  high: number;
  severe: number;
  no_travel: number;
}

export interface RouteOption {
  id: string;
  name: string;
  rank: number;
  via: string[];
  roads: { name: string; miles: number }[];
  distance_mi: number;
  timing: {
    car_duration_s: number;
    truck_drive_s: number;
    total_elapsed_s: number;
    arrival: string;
    hos: { rests_10h: number; breaks_30m: number };
  };
  risk: {
    miles_by_level: MilesByLevel;
    unknown_miles: number;
    avg_risk: number | null;
    max_level: Level | null;
  };
  checkpoints: Checkpoint[];
  segments: Segment[];
  /** [lat, lng, mile, elapsed_s] */
  path: [number, number, number, number][];
}

export interface Plan {
  origin: Place;
  destination: Place;
  departure: string;
  load_lb: number;
  interval_mi: number;
  routes: RouteOption[];
  recommendation: {
    route_id: string;
    headline: string;
    comparisons: { route_id: string; decided_by: string; text: string }[];
  };
  warnings: string[];
  assumptions: Record<string, string | number | boolean>;
  timings: Record<string, number>;
}

export type HeatLayer = "risk" | "wind" | "rain" | "snow";

export interface Heatmap {
  cell_deg: number;
  cells: [number, number][];
  start: string;
  hours: number;
  available: number[];
  layers: Record<HeatLayer, number[]>;
}

export interface PlanRequest {
  origin: Place | string;
  destination: Place | string;
  departure: string;
  load_weight_lb: number;
  interval_mi: 10 | 25 | 50;
}
