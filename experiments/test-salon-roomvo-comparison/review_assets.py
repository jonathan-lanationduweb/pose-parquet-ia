"""Grid from the engine's own metric homography + 100 % crops. No processing of the render itself."""
import json, sys
from pathlib import Path
import cv2, numpy as np
sys.path.insert(0, 'experiments/oracle-roomvo-benchmark-v1-claude')
import oracle_lib as ol  # reuse the grid drawer only
R = Path('review/test-salon-roomvo-comparison')
info = json.loads((R / 'automatic/info.json').read_text(encoding='utf-8'))
src = cv2.imread(str(R / 'source/source.png')); ren = cv2.imread(str(R / 'automatic/render.png'))
floor = cv2.imread(str(R / 'automatic/floor-mask.png'), 0); occ = cv2.imread(str(R / 'automatic/occluder-mask.png'), 0)
assert src.shape == ren.shape and floor.shape == src.shape[:2]
H = np.asarray(info['camera']['H_floor_to_image_metric'], float).reshape(3, 3)
cv2.imwrite(str(R / 'automatic/perspective-grid.png'), ol.grid_overlay(src, H, floor, occ, step=0.5))
cv2.imwrite(str(R / 'automatic/masks-overlay.png'), ol.mask_overlay(src, floor, occ))
h, w = floor.shape
ys = np.nonzero((floor > 127).any(1))[0]; y0, y1 = ys.min(), ys.max()
def at(f):
    y = int(y0 + (y1 - y0) * f); xs = np.nonzero(floor[y] > 127)[0]; return int(np.median(xs)), y
# Fixed boxes chosen from the SOURCE content (objects / wall line), identical for every image.
boxes = {'foreground': at(.85), 'middle': at(.45), 'background': at(.08),
         'sofa-rug-table': (1100, 560), 'wall-floor': (380, 455)}
CW, CH = 480, 300
meta = {}
for name, (cx, cy) in boxes.items():
    x0 = int(np.clip(cx - CW // 2, 0, w - CW)); y0b = int(np.clip(cy - CH // 2, 0, h - CH))
    meta[name] = [x0, y0b, CW, CH]
    for tag, im in (('source', src), ('render', ren)):
        cv2.imwrite(str(R / f'crops/{name}-{tag}-100.png'), im[y0b:y0b + CH, x0:x0 + CW])
(R / 'crops/crop-boxes.json').write_text(json.dumps({'unit': 'source px [x, y, w, h], 100 % pixel copy', 'boxes': meta}, indent=2))
print(meta)
