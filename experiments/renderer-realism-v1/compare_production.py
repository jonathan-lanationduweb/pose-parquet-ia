"""Production maps (app/services/realism_maps.py) vs benchmark maps, SAME inputs (engine masks)."""
import json, sys, time
from pathlib import Path
import cv2, numpy as np
sys.path.insert(0, '.')
from app.services.realism_maps import compute_realism_maps, encode_realism_maps
R = Path('review/renderer-realism-v1')
out = {}
for s in ['test-salon', 'bureau-vide', 'salle-a-manger', 'premibel-chambre']:
    photo = cv2.imread(str(R / s / 'inputs/photo.png'))
    floor = cv2.imread(str(R / s / 'inputs/floor.png'), 0); occ = cv2.imread(str(R / s / 'inputs/occ.png'), 0)
    best = 1e9
    for _ in range(3):
        t = time.perf_counter(); m = compute_realism_maps(photo, floor, occ); payload = encode_realism_maps(m); best = min(best, time.perf_counter() - t)
    h, w = floor.shape
    exp_stats = json.loads((R / s / 'maps/maps.json').read_text())
    ei = cv2.imread(str(R / s / 'maps/illumination.png')); eg = (ei[:, :, 2].astype(np.float32) + ei[:, :, 1].astype(np.float32) * 256) / 16384
    pg = cv2.resize(m.illumination, (w, h), interpolation=cv2.INTER_LINEAR)
    vis = (floor > 127) & (occ < 20)
    rel = np.abs(pg / eg - 1)[vis]
    ec = cv2.imread(str(R / s / 'maps/contact.png'), 0).astype(np.float32) / 255
    et = cv2.imread(str(R / s / 'maps/tint.png'))[:, :, ::-1].astype(np.float32); et = 1 + (et - 128) / 1280
    pt = cv2.resize(m.tint, (w, h), interpolation=cv2.INTER_LINEAR)
    out[s] = {'bestSeconds': round(best, 3), 'timingsMs': m.stats['timingsMs'],
              'chosenK': [exp_stats['chosenCoringK'], m.stats['chosenCoringK']],
              'leakage': [exp_stats['leakageSlopeOfSourcePattern']['chosen'], m.stats['leakageSlope']],
              'illumRelDiff': {'mean': round(float(rel.mean()), 4), 'p99': round(float(np.percentile(rel, 99)), 4), 'max': round(float(rel.max()), 4)},
              'contactAbsDiff': {'mean': round(float(np.abs(m.contact - ec)[vis].mean()), 5), 'max': round(float(np.abs(m.contact - ec)[vis].max()), 4)},
              'tintAbsDiffMax': round(float(np.abs(pt - et)[vis].max()), 4),
              'srcFloorLum': [exp_stats['sourceFloorMedianLinearLum'], m.stats['sourceFloorLinearLum']],
              'payloadKB': {k: round(len(payload[k]['data']) / 1024, 1) for k in ('illumination', 'tint', 'contact')}}
    print(s, json.dumps(out[s]))
Path('review/renderer-realism-v1-product-integration/production-vs-benchmark-maps.json').write_text(json.dumps(out, indent=2))
