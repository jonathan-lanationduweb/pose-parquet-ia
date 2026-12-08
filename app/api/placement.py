"""Bounded lightweight calibration evidence; no segmentation/model inference."""
import io
import math
import json
import numpy as np
from PIL import Image, UnidentifiedImageError
from fastapi import APIRouter, File, Form, UploadFile, HTTPException
from starlette.concurrency import run_in_threadpool
from app.api.analyze import _read_capped
from app.services.placement_constraints import extract_constraints
router=APIRouter(prefix='/v1',tags=['placement'])

@router.post('/placement-constraints')
async def constraints(image: UploadFile=File(...), polygon: str=Form('[]'), occluders: str=Form('[]')):
    data=await _read_capped(image,4*1024*1024)
    try:
        objects=json.loads(occluders)
        if not isinstance(objects,list) or len(objects)>512 or sum(len(p) for p in objects)>12000: raise ValueError()
        objects=[[{'x':float(p['x']),'y':float(p['y'])} for p in poly] for poly in objects]
        points=json.loads(polygon)
        if not isinstance(points,list) or len(points)>2048: raise ValueError()
        points=[{'x':float(p['x']),'y':float(p['y'])} for p in points]
        if any(not math.isfinite(v) or abs(v)>16 for poly in [points,*objects] for p in poly for v in p.values()): raise ValueError()
        photo=Image.open(io.BytesIO(data))
        if photo.width*photo.height>4_000_000: raise ValueError()
        photo.thumbnail((900,900))
        rgb=np.array(photo.convert('RGB'))
    except (ValueError,KeyError,TypeError,UnidentifiedImageError,Image.DecompressionBombError):
        raise HTTPException(422,'Invalid calibration image or polygon')
    return await run_in_threadpool(extract_constraints,rgb,points,objects)
