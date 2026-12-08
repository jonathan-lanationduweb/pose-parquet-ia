"""Isolated GeoCalib evaluation. No production imports, installation or image upload."""
from pathlib import Path
import json
import sys
import time

ROOT=Path(__file__).resolve().parents[1]
EXP=ROOT/'review/placement-assisted-v3/experiments'
sys.path[:0]=[str(EXP/'deps'),str(EXP/'geocalib-source')]
import torch
from geocalib import GeoCalib

def main():
    torch.set_num_threads(4)
    torch.hub.set_dir(str(EXP/'torch-cache'))
    model=GeoCalib().eval()
    cases=[]
    for name in ['thin-legs','sofa','plant','dark']:
        cases.append((name,ROOT/f'review/foreground-mask-v5/{name}/01-original.png'))
    for name in ['chambre','petite-piece','chambre-parisienne','salon-angle']:
        raw=json.loads((ROOT/f'web/data/scenes/{name}.json').read_text())
        cases.append((name,ROOT/'web/assets/images'/raw['image']['file']))
    cases.append(('tilted-control',ROOT/'review/parquet-placement/tilted-control/source.png'))
    results=[]
    for name,photo in cases:
        start=time.perf_counter()
        try:
            out=model.calibrate(model.load_image(photo))
            record={'scene':name,'focal':out['camera'].f.tolist(),'principalPoint':out['camera'].c.tolist(),'gravity':out['gravity'].vec3d.tolist(),'rp':out['gravity'].rp.tolist(),
                    'uncertainty':{k:v.tolist() for k,v in out.items() if 'uncertainty' in k},'milliseconds':(time.perf_counter()-start)*1000,
                    'scaleState':'ASSUMED_REFERENCE','source':'official cvg/GeoCalib pinhole weights, CPU, no private photo upload'}
        except Exception as error:record={'scene':name,'error':str(error),'milliseconds':(time.perf_counter()-start)*1000}
        results.append(record)
        (EXP/'geocalib-results.json').write_text(json.dumps(results,indent=2),encoding='utf8')
        print(name,record.get('focal'),record.get('error'),round(record['milliseconds']),flush=True)
if __name__=='__main__':main()
