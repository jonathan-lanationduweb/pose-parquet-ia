import numpy as np
from app.services.camera_geometry import Segment
from app.services.placement_constraints import extract_constraints


def test_single_long_segment_cannot_establish_architectural_axis(monkeypatch):
    monkeypatch.setattr('app.services.placement_constraints.detect_segments',lambda _: [Segment(0,100,800,200)])
    result=extract_constraints(np.zeros((600,800,3),np.uint8),[])
    assert result['vanishingPoints']==[]
    assert result['scaleState']=='ASSUMED_REFERENCE'


def test_furniture_and_texture_do_not_become_architectural_consensus(monkeypatch):
    segments=[Segment(20,300+i*25,750,300+i*25) for i in range(8)]
    monkeypatch.setattr('app.services.placement_constraints.detect_segments',lambda _:segments)
    poly=[{'x':0,'y':.4},{'x':1,'y':.4},{'x':1,'y':1},{'x':0,'y':1}]
    result=extract_constraints(np.zeros((600,800,3),np.uint8),poly,[poly])
    assert result['counts']['furniture']==8
    assert not any(v['reliable'] for v in result['vanishingPoints'])


def test_no_visual_reference_becomes_measured():
    result=extract_constraints(np.zeros((600,800,3),np.uint8),[])
    assert result['scaleReferences']==[]
    assert result['semanticClassification'] is False
    assert result['verticalVP'] is None


def test_endpoint_rejects_malformed_polygon_and_oversized_dimensions(client):
    import io
    from PIL import Image
    stream=io.BytesIO();Image.new('RGB',(40,40)).save(stream,format='PNG')
    result=client.post('/v1/placement-constraints',files={'image':('room.png',stream.getvalue(),'image/png')},data={'polygon':'{}'})
    assert result.status_code==422


def test_endpoint_blank_photo_is_not_a_measured_camera(client):
    import io
    from PIL import Image
    stream=io.BytesIO();Image.new('RGB',(80,80)).save(stream,format='PNG')
    result=client.post('/v1/placement-constraints',files={'image':('room.png',stream.getvalue(),'image/png')})
    assert result.status_code==200
    assert result.json()['vanishingPoints']==[]
    assert result.json()['scaleState']=='ASSUMED_REFERENCE'
