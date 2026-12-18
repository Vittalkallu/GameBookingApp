/**
 * OpenStreetMap + Leaflet map of search results. The list is the primary, accessible view;
 * the map is an optional extra that only loads tiles once the user opens it (tiles come from
 * VITE_MAP_TILE_URL, default the public OpenStreetMap servers, so offline it shows markers on
 * a blank background). Markers are vector circles, so no image assets are needed.
 */
import "leaflet/dist/leaflet.css";

import L from "leaflet";
import { useEffect, useRef } from "react";

export interface MapPoint {
  id: string;
  name: string;
  href: string;
  lat: number;
  lng: number;
}

const TILE_URL =
  (import.meta.env.VITE_MAP_TILE_URL as string | undefined) ??
  "https://tile.openstreetmap.org/{z}/{x}/{y}.png";

export function FacilityMap({
  points,
  center,
  onOpen,
}: {
  points: MapPoint[];
  center?: { lat: number; lng: number } | null;
  onOpen: (href: string) => void;
}) {
  const el = useRef<HTMLDivElement>(null);
  const map = useRef<L.Map | null>(null);
  const layer = useRef<L.LayerGroup | null>(null);

  useEffect(() => {
    if (!el.current) return;
    const m = L.map(el.current, { scrollWheelZoom: false });
    L.tileLayer(TILE_URL, {
      maxZoom: 19,
      attribution: "&copy; OpenStreetMap contributors",
    }).addTo(m);
    map.current = m;
    layer.current = L.layerGroup().addTo(m);
    return () => {
      m.remove();
      map.current = null;
    };
  }, []);

  useEffect(() => {
    const m = map.current;
    const group = layer.current;
    if (!m || !group) return;
    group.clearLayers();
    const bounds: L.LatLngExpression[] = [];
    for (const p of points) {
      const marker = L.circleMarker([p.lat, p.lng], {
        radius: 9,
        color: "#14532d",
        weight: 2,
        fillColor: "#16a34a",
        fillOpacity: 0.9,
      });
      // Build the popup with DOM APIs: facility names are user content, never HTML.
      const link = document.createElement("a");
      link.href = p.href;
      link.textContent = p.name;
      link.className = "font-semibold text-green-800 underline";
      link.addEventListener("click", (e) => {
        e.preventDefault();
        onOpen(p.href);
      });
      marker.bindPopup(link).addTo(group);
      bounds.push([p.lat, p.lng]);
    }
    if (center) {
      L.circleMarker([center.lat, center.lng], {
        radius: 6,
        color: "#1e3a8a",
        fillColor: "#3b82f6",
        fillOpacity: 1,
      })
        .bindTooltip("You are here")
        .addTo(group);
      bounds.push([center.lat, center.lng]);
    }
    if (bounds.length > 1) m.fitBounds(L.latLngBounds(bounds), { padding: [32, 32], maxZoom: 14 });
    else if (bounds.length === 1) m.setView(bounds[0] as L.LatLngExpression, 13);
    else m.setView([39.5, -98.35], 4); // the contiguous US
  }, [points, center, onOpen]);

  return (
    <div
      ref={el}
      role="region"
      aria-label="Map of results. The list has the same information."
      className="h-80 w-full overflow-hidden rounded-2xl ring-1 ring-slate-200 sm:h-96"
    />
  );
}
