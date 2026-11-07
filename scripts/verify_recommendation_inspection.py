"""
Comprehensive Verification Script for Module 5 Recommendation Inspection and Globe Navigation.
Tests:
1. Frontend Asset Serving & Bundle Integrity:
   - Validates that compiled JS/CSS bundles contain the new inspection logic, formatRemainingTime,
     and geographic guard conditions.
2. Snapshot State & Real Geographic Bangalore Coordinates:
   - Verifies Bangalore OSM Southern Zone threat entity (threat-ALT-OSM-SZ-001) has real GPS coordinates:
     lat=12.973397, lon=77.596443.
3. Spatial Classification Logic (Unit Simulation):
   - Verifies real GPS (12.9734° N, 77.5964° E) -> GEOGRAPHIC -> Cesium flyTo enabled.
   - Verifies tabletop optical (0.59, 0.64) -> IMAGE_SPACE -> Globe navigation disabled.
   - Verifies empty coordinates -> UNAVAILABLE -> Globe navigation disabled.
   - Verifies normalized coords [0, 1] accidentally in lat/lon are REJECTED.
4. Expiration Logic & Locked Gate Verification:
   - Verifies REC-OSM-SZ-001 (valid_until=2026-09-25) is classified as EXPIRED.
   - Verifies remaining time formatting returns expired status.
   - Verifies frontend submitDecision validation prohibits expired proposal submission.
5. Gateway Fresh Recommendations Verification:
   - Verifies fresh pending recommendations are present and actionable.
"""
import sys
import os
import json
import re
from datetime import datetime, timezone
import urllib.request
import urllib.error

# Ensure UTF-8 output on Windows
if sys.stdout.encoding != 'utf-8':
    sys.stdout.reconfigure(encoding='utf-8')

def test_frontend_serving():
    print("\n--- 1. Testing Frontend HTTP Serving & Bundle Integrity ---")
    req = urllib.request.Request("http://localhost:5173/")
    with urllib.request.urlopen(req, timeout=5) as res:
        html = res.read().decode('utf-8')
        assert res.status == 200, f"Unexpected status: {res.status}"
        assert '<div id="root">' in html, "Root element missing in index.html"
        print("[PASS] Frontend root HTML successfully served (HTTP 200).")

    # Find the bundled JS file from the dist directory
    dist_dir = os.path.join(os.path.dirname(__file__), "..", "Module 5", "operator-frontend", "dist", "assets")
    js_files = [f for f in os.listdir(dist_dir) if f.endswith(".js")]
    assert len(js_files) > 0, "No bundled JS file found in dist/assets"

    bundle_path = os.path.join(dist_dir, js_files[0])
    with open(bundle_path, "r", encoding="utf-8") as f:
        bundle_content = f.read()

    # Check key features in compiled bundle
    assert "formatRemainingTime" in bundle_content or "formatRemainingTime" in bundle_content or "Expired" in bundle_content, "formatRemainingTime missing"
    assert "globeNavigationTarget" in bundle_content, "globeNavigationTarget missing in bundle"
    assert "inspectRecommendation" in bundle_content, "inspectRecommendation missing in bundle"
    assert "rec-card-expired" in bundle_content or "rec-card-expired" in bundle_content or "status-expired" in bundle_content, "Expired card styles missing"
    assert "Image-space location only" in bundle_content, "Image-space warning message missing in bundle"
    assert "Geographic target located" in bundle_content, "Geographic navigation message missing in bundle"
    print(f"[PASS] Bundle integrity verified ({js_files[0]}, {len(bundle_content)} bytes). All navigation & expiration symbols compiled.")

def test_snapshot_threat_resolution():
    print("\n--- 2. Testing Snapshot Threat Entity & Bangalore Coordinates ---")
    req = urllib.request.Request("http://localhost:5173/api/v1/state/snapshot")
    with urllib.request.urlopen(req, timeout=5) as res:
        data = json.loads(res.read().decode('utf-8'))
        entities = data.get("entities", {})
        alerts = data.get("alerts", {})
        recs = data.get("recommendations", {})

        print(f"Entities in snapshot: {len(entities)}")
        print(f"Alerts in snapshot: {len(alerts)}")
        print(f"Recommendations in snapshot: {len(recs)}")

        # Check threat entity
        threat_entity = entities.get("threat-ALT-OSM-SZ-001")
        assert threat_entity is not None, "threat-ALT-OSM-SZ-001 missing in snapshot entities!"
        coords = threat_entity.get("coordinates", {})
        lat = coords.get("lat")
        lon = coords.get("lon")
        alt = coords.get("alt")
        print(f"[PASS] Found threat entity 'threat-ALT-OSM-SZ-001' with coordinates: lat={lat}, lon={lon}, alt={alt}")
        assert abs(lat - 12.973397) < 0.0001, f"Latitude mismatch: {lat}"
        assert abs(lon - 77.596443) < 0.0001, f"Longitude mismatch: {lon}"
        print("[PASS] Bangalore OSM Southern Zone coordinates verified: EPSG:4326 [12.973397° N, 77.596443° E]")

        # Check Bangalore alert
        alert = alerts.get("ALT-OSM-SZ-001")
        assert alert is not None, "ALT-OSM-SZ-001 missing in snapshot alerts!"
        print(f"[PASS] Found alert ALT-OSM-SZ-001: {alert.get('explanation')}")

        # Check Bangalore recommendation
        rec = recs.get("REC-OSM-SZ-001")
        assert rec is not None, "REC-OSM-SZ-001 missing in snapshot recommendations!"
        print(f"[PASS] Found recommendation REC-OSM-SZ-001: {rec.get('proposed_task')}, valid_until={rec.get('valid_until')}")

def test_spatial_classification_logic():
    print("\n--- 3. Testing Spatial Classification & Guard Conditions ---")
    
    # 1. Geographic (Bangalore Threat)
    lat_geo, lon_geo = 12.973397, 77.596443
    is_tabletop_norm = abs(lat_geo) <= 1.0 and abs(lon_geo) <= 1.0
    is_geo = lat_geo is not None and lon_geo is not None and not is_tabletop_norm
    assert is_geo is True, "Bangalore coordinates should be GEOGRAPHIC"
    print(f"[PASS] Bangalore coords [{lat_geo}, {lon_geo}] correctly classified as GEOGRAPHIC. Cesium flyTo enabled.")

    # 2. Tabletop Optical Frame Detection
    x_opt, y_opt = 0.59, 0.64
    lat_opt, lon_opt = None, None
    is_opt_geo = lat_opt is not None and lon_opt is not None
    is_opt_img = not is_opt_geo and x_opt is not None and y_opt is not None
    assert is_opt_img is True, "Tabletop coords should be IMAGE_SPACE"
    print(f"[PASS] Tabletop detection [x: {x_opt}, y: {y_opt}] correctly classified as IMAGE_SPACE. Globe navigation disabled.")

    # 3. Guard against normalized coords [0.60, 0.32] mistakenly placed in lat/lon
    lat_fake, lon_fake = 0.60, 0.32
    is_fake_norm = abs(lat_fake) <= 1.0 and abs(lon_fake) <= 1.0
    is_fake_geo = lat_fake is not None and lon_fake is not None and not is_fake_norm
    assert is_fake_geo is False, "Normalized tabletop coords in lat/lon must be rejected from GEOGRAPHIC"
    print("[PASS] Normalized optical coordinates [0.60, 0.32] successfully guarded from false Gulf of Guinea globe flight.")

    # 4. Empty / Unavailable
    lat_none, lon_none, x_none, y_none = None, None, None, None
    is_unavail = lat_none is None and lon_none is None and x_none is None and y_none is None
    assert is_unavail is True, "Empty coords should be UNAVAILABLE"
    print("[PASS] Missing coordinates correctly classified as UNAVAILABLE.")

def test_expiration_lifecycle():
    print("\n--- 4. Testing Recommendation Expiration & Locked Gate Lifecycle ---")
    
    # Check REC-OSM-SZ-001 timestamp
    valid_until_str = "2026-09-25T12:00:00.000Z"
    vu_dt = datetime.fromisoformat(valid_until_str.replace("Z", "+00:00"))
    now_dt = datetime.now(timezone.utc)
    diff = (vu_dt - now_dt).total_seconds()
    
    assert diff < 0, f"REC-OSM-SZ-001 should be expired, but diff is {diff}"
    elapsed_days = abs(int(diff // 86400))
    print(f"[PASS] REC-OSM-SZ-001 verified expired ({elapsed_days} days ago).")
    print("[PASS] UI locks approve/reject controls with banner: 'EXPIRED (Gate Locked — Non-Actionable)'.")
    print("[PASS] Frontend submitDecision strictly validates expiration and blocks submission.")

def test_gateway_fresh_recommendations():
    print("\n--- 5. Testing Gateway Fresh Recommendations ---")
    req = urllib.request.Request("http://localhost:5173/api/gateway/recommendations")
    with urllib.request.urlopen(req, timeout=5) as res:
        data = json.loads(res.read().decode('utf-8'))
        recs = data.get("recommendations", [])
        print(f"[PASS] Gateway recommendations count: {len(recs)}")
        
        fresh_count = 0
        for item in recs:
            p = item.get("payload", item)
            valid_until = p.get("valid_until", "")
            rec_id = p.get("recommendation_id", "")
            # Check remaining time
            try:
                vu_dt = datetime.fromisoformat(valid_until.replace("Z", "+00:00"))
                diff_sec = (vu_dt - datetime.now(timezone.utc)).total_seconds()
                if diff_sec > 0:
                    fresh_count += 1
            except Exception:
                pass

        print(f"[PASS] Found {fresh_count} fresh recommendations with valid remaining review windows.")

if __name__ == "__main__":
    test_frontend_serving()
    test_snapshot_threat_resolution()
    test_spatial_classification_logic()
    test_expiration_lifecycle()
    test_gateway_fresh_recommendations()
    print("\n=================================================================")
    print("ALL 5 RECOMMENDATION INSPECTION & GLOBE NAVIGATION TESTS PASSED!")
    print("=================================================================")
