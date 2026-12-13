// frontend/js/map-render.js

let leafletMap = null;
let markersLayer = null;

const DAY_COLORS = ['#3B82F6', '#10B981', '#F59E0B', '#8B5CF6', '#EC4899', '#14B8A6', '#6366F1'];

function _esc(str) {
  if (typeof escapeHtml === 'function') return escapeHtml(str);
  return String(str || '').replace(/[&<>"']/g, (c) => (
    { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]
  ));
}

function initItineraryMap(containerId = 'mapContainer') {
  const el = document.getElementById(containerId);
  if (!el) return;
  if (leafletMap) {
    setTimeout(() => { try { leafletMap.invalidateSize(); } catch (_) {} }, 100);
    return;
  }

  leafletMap = L.map(containerId).setView([20.5937, 78.9629], 5);

  L.tileLayer('https://tile.openstreetmap.org/{z}/{x}/{y}.png', {
    maxZoom: 19,
    attribution: '© OpenStreetMap contributors'
  }).addTo(leafletMap);

  markersLayer = L.layerGroup().addTo(leafletMap);
}

function renderMapMarkers(itinerary) {
  if (!leafletMap || !markersLayer) return;
  markersLayer.clearLayers();

  const bounds = [];

  // 1. Hotel Marker
  const hotel = itinerary && itinerary.chosen_hotel;
  if (hotel && hotel.latitude && hotel.longitude) {
    const lat = parseFloat(hotel.latitude);
    const lon = parseFloat(hotel.longitude);
    if (!Number.isNaN(lat) && !Number.isNaN(lon)) {
      bounds.push([lat, lon]);

      const safeName = _esc(hotel.name || 'Hotel');
      const checkinTime = _esc(hotel.check_in_time || '14:00');

      const hotelIcon = L.divIcon({
        className: 'custom-map-pin hotel-pin',
        html: `<div style="display:inline-block;background:#18181b;color:#f4f4f5;border:1px solid #FAA12A;padding:4px 10px;border-radius:999px;font-size:11px;font-weight:600;box-shadow:0 4px 12px rgba(0,0,0,0.5);white-space:nowrap;">Stay: ${safeName}</div>`,
        iconSize: null,
        iconAnchor: [0, 14]
      });

      L.marker([lat, lon], { icon: hotelIcon })
        .bindPopup(`<b>${safeName}</b><br>Check-in: ${checkinTime}`)
        .addTo(markersLayer);
    }
  }

  // 2. Day-colored Activity Markers (when coordinates are present)
  const days = (itinerary && itinerary.days) || [];
  days.forEach((day, dayIdx) => {
    const color = DAY_COLORS[dayIdx % DAY_COLORS.length];
    (day.events || []).forEach((ev) => {
      if (!ev.latitude || !ev.longitude) return;
      const lat = parseFloat(ev.latitude);
      const lon = parseFloat(ev.longitude);
      if (Number.isNaN(lat) || Number.isNaN(lon)) return;

      bounds.push([lat, lon]);
      const safeTitle = _esc(ev.title || 'Activity');
      const safeTime = _esc(ev.time || '');

      const pinIcon = L.divIcon({
        className: 'custom-map-pin',
        html: `<div style="width:14px;height:14px;border-radius:50%;background:${color};border:2px solid #0F0F0F;box-shadow:0 2px 6px rgba(0,0,0,0.6);"></div>`,
        iconSize: [14, 14]
      });

      L.marker([lat, lon], { icon: pinIcon })
        .bindPopup(`<b>Day ${dayIdx + 1}</b> · ${safeTime}<br>${safeTitle}`)
        .addTo(markersLayer);
    });
  });

  if (bounds.length > 0) {
    leafletMap.fitBounds(bounds, { maxZoom: 14, padding: [40, 40] });
  }

  setTimeout(() => {
    try {
      if (leafletMap) leafletMap.invalidateSize();
    } catch (_) {}
  }, 250);
}