"""Verification script for Geospatial Threat Visualization & Integration."""
import sys
import json
import urllib.request
import urllib.error

if hasattr(sys.stdout, 'reconfigure'):
    sys.stdout.reconfigure(encoding='utf-8')

def test_endpoint(url, name):
    try:
        req = urllib.request.Request(url, headers={'Accept': 'application/json'})
        with urllib.request.urlopen(req, timeout=5) as resp:
            data = json.loads(resp.read().decode('utf-8'))
            print(f"[PASS] {name}: HTTP {resp.status}")
            return data
    except Exception as e:
        print(f"[FAIL] {name}: {e}")
        return None

def main():
    print("=== GEOSPATIAL THREAT MAP INTEGRATION VERIFICATION ===")
    
    # 1. Module 6 Gateway Alerts
    gw_alerts_data = test_endpoint("http://127.0.0.1:8000/api/alerts", "Module 6 Gateway /api/alerts")
    if gw_alerts_data:
        gw_alerts = gw_alerts_data.get('alerts', []) if isinstance(gw_alerts_data, dict) else gw_alerts_data
        print(f"       Gateway alert count: {len(gw_alerts)}")
        for a in gw_alerts[:3]:
            payload = a.get('payload', a)
            spatial = payload.get('spatial_evidence', {})
            print(f"       - ID: {payload.get('alert_id')}, Risk: {payload.get('risk_level')}, Coords: {spatial.get('coordinates')}")

    # 2. Module 6 Gateway Recommendations
    gw_recs_data = test_endpoint("http://127.0.0.1:8000/api/recommendations", "Module 6 Gateway /api/recommendations")
    if gw_recs_data:
        gw_recs = gw_recs_data.get('recommendations', []) if isinstance(gw_recs_data, dict) else gw_recs_data
        print(f"       Gateway recommendation count: {len(gw_recs)}")
        for r in gw_recs[:3]:
            payload = r.get('payload', r)
            print(f"       - ID: {payload.get('recommendation_id')}, Status: {payload.get('status')}, Alert: {payload.get('alert_id')}")

    # 3. Module 5 Backend State Snapshot
    snap = test_endpoint("http://127.0.0.1:8005/api/v1/state/snapshot", "Module 5 Backend /api/v1/state/snapshot")
    if snap:
        entities_raw = snap.get('entities', {})
        entities = list(entities_raw.values()) if isinstance(entities_raw, dict) else entities_raw
        alerts_raw = snap.get('alerts', {})
        alerts = list(alerts_raw.values()) if isinstance(alerts_raw, dict) else alerts_raw
        recs_raw = snap.get('recommendations', {})
        recs = list(recs_raw.values()) if isinstance(recs_raw, dict) else recs_raw
        
        print(f"       Snapshot entities: {len(entities)}")
        print(f"       Snapshot alerts: {len(alerts)}")
        print(f"       Snapshot recommendations: {len(recs)}")

        # Check threat entities specifically
        threat_entities = [e for e in entities if str(e.get('entity_id', '')).startswith('threat-') or 'ALT-' in str(e.get('entity_id', ''))]
        print(f"       Threat entities for 3D Globe: {len(threat_entities)}")
        for te in threat_entities[-5:]:
            coords = te.get('coordinates', {})
            attrs = te.get('attributes', {})
            print(f"       - Entity: {te.get('entity_id')}, Class: {te.get('entity_type')}, Lat: {coords.get('lat')}, Lon: {coords.get('lon')}, Alt: {coords.get('alt')}, Risk: {attrs.get('risk_level')}")

    # 4. Frontend Reverse Proxy via Nginx
    fe_snap = test_endpoint("http://127.0.0.1:5173/api/v1/state/snapshot", "Frontend Proxy /api/v1/state/snapshot")
    if fe_snap:
        fe_entities = fe_snap.get('entities', {})
        print(f"       Frontend proxied successfully! Entities: {len(fe_entities)}")

    print("=====================================================")

if __name__ == '__main__':
    main()
