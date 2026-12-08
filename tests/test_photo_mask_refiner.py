import numpy as np
from app.services.photo_mask_refiner import refine_photo_mask
from scripts.refine_catalogue_foreground import refine_scene
from scripts.apply_scene_mask_review import raster

def test_local_foreground_colours_do_not_keep_brown_floor_halo():
    im=np.full((100,160,3),[170,115,70],np.uint8)
    im[25:75,20:70]=[225,225,220];im[25:75,100:140]=[85,45,25]
    objects=np.zeros((100,160),bool);objects[21:79,16:74]=True;objects[25:75,100:140]=True
    result=refine_photo_mask(im,np.ones_like(objects),objects)
    assert not result.visible_floor[50,45]
    assert result.visible_floor[50,17]
    assert not result.visible_floor[50,115]
    assert np.array_equal(result.visible_floor,refine_photo_mask(im,np.ones_like(objects),objects).visible_floor)

def test_fixture_and_slender_support_survive():
    im=np.full((70,100,3),[180,140,90],np.uint8);im[15:50,40:43]=[30,30,35];im[55:58,10:30]=[110,70,30]
    objects=np.zeros((70,100),bool);objects[15:50,40:43]=True;objects[55:58,10:30]=True
    fixture=np.zeros_like(objects);fixture[55:58,10:30]=True
    result=refine_photo_mask(im,np.ones_like(objects),objects,immutable=fixture)
    assert not result.visible_floor[30,41]
    assert not result.visible_floor[56,20]

def test_reconstructed_support_preserves_geometry_and_foreground():
    scene={'image':{'width':100,'height':80},'camera':{'heightM':1.5},'planes':{'sol':{'sentinel':42}},'light':{'strength':.7},'surfaces':[{'id':'sol'}],
      'floorZones':[{'id':'zone','surfaceId':'sol','planeRef':'sol','mask':{'polygon':[{'x':.1,'y':.3},{'x':.9,'y':.3},{'x':.9,'y':1},{'x':.6,'y':1},{'x':.6,'y':.6},{'x':.4,'y':.6},{'x':.4,'y':1},{'x':.1,'y':1}],'holes':[]}}],
      'occluders':[{'id':'object','kind':'furniture','polygon':[{'x':.4,'y':.5},{'x':.6,'y':.5},{'x':.6,'y':1},{'x':.4,'y':1}]}]}
    im=np.full((80,100,3),[180,120,70],np.uint8);im[40:,40:60]=[240,240,235]
    labels=np.full((80,100),3,np.int32);labels[40:,40:60]=10
    out,stats=refine_scene(scene,im,labels)
    for key in ['camera','planes','image','light','surfaces']:assert out[key]==scene[key]
    assert len(out['floorZones'])==1
    support=raster((80,100),out['floorZones'][0]['mask']['polygon']);blocked=np.zeros_like(support)
    for o in out['occluders']:blocked|=raster((80,100),o['polygon'],o.get('holes',[]))
    assert support[60,50] and blocked[60,50]
    assert not support[10,50] and not support[60,5]
    assert stats['recoveredSupportPixels']>0

def test_local_envelope_keeps_open_floor_enclosed_by_merged_instance():
    # Island + stools + chair merged into one instance: brown object parts look like the brown floor.
    im=np.full((160,240,3),[150,100,60],np.uint8)
    im[40:120,20:60]=[140,95,55];im[40:120,180:220]=[40,40,45];im[40:46,20:220]=[40,40,45]
    objects=np.zeros((160,240),bool);objects[40:120,20:60]=True;objects[40:120,180:220]=True;objects[40:46,20:220]=True
    default=refine_photo_mask(im,np.ones_like(objects),objects)
    assert np.array_equal(default.visible_floor,refine_photo_mask(im,np.ones_like(objects),objects,convex_envelope=True).visible_floor)
    local=refine_photo_mask(im,np.ones_like(objects),objects,convex_envelope=False)
    assert local.visible_floor[100,120]
    assert not local.visible_floor[80,200] and not local.visible_floor[43,120]

def test_local_envelope_releases_only_floor_continuous_with_visible_floor():
    from app.services.photo_mask_refiner import _continuous_release
    rng=np.random.default_rng(0)
    im=(np.full((120,240,3),150)+rng.integers(-3,4,(120,240,3))).astype(np.uint8)
    floor=np.zeros((120,240),bool);floor[80:,:]=True
    occ=np.zeros_like(floor)
    proposal=np.zeros_like(floor)
    proposal[50:80,10:70]=True                        # continues the floor: released
    proposal[50:80,90:150]=True;im[50:80,90:150]=60   # ends on a contour (shelf front): kept
    proposal[10:30,180:230]=True                      # isolated island: kept
    released=_continuous_release(im,floor,proposal,occ,10)
    assert released[60,40] and not released[60,120] and not released[20,200]

def test_enclosed_floor_release_needs_model_floor_and_floor_colour():
    # Enclosed Floor Release V1: an island of proposal that touches no visible floor.
    from app.services.photo_mask_refiner import _enclosed_floor_release
    rng=np.random.default_rng(1)
    im=(np.full((200,300,3),[170,130,90])+rng.integers(-3,4,(200,300,3))).astype(np.uint8)
    floor=np.zeros((200,300),bool);floor[150:,:]=True
    model=np.zeros_like(floor)
    proposal=np.zeros_like(floor)
    proposal[20:60,20:80]=True;model[20:60,20:80]=True          # floor colour + model floor: released
    proposal[20:60,120:180]=True;model[20:60,120:180]=True
    im[20:60,120:180]=[90,90,160]                               # model says floor, colour differs: kept
    proposal[20:60,220:280]=True                                # floor colour, model says object: kept
    proposal[100:149,20:80]=True;model[100:149,20:80]=True      # touches visible floor: not decided here
    proposal[80:84,140:144]=True;model[80:84,140:144]=True      # too small: kept
    released=_enclosed_floor_release(im,floor,proposal,model)
    assert released[40,50]
    assert not released[40,150] and not released[40,250] and not released[120,50] and not released[82,142]

def test_enclosed_floor_release_off_is_identical():
    rng=np.random.default_rng(2)
    im=(np.full((160,240,3),[150,100,60])+rng.integers(-3,4,(160,240,3))).astype(np.uint8)
    objects=np.zeros((160,240),bool);objects[40:120,20:60]=True;objects[40:120,180:220]=True;objects[40:46,20:220]=True
    dom=np.ones_like(objects)
    a=refine_photo_mask(im,dom,objects,convex_envelope=False,junction_step=True)
    b=refine_photo_mask(im,dom,objects,convex_envelope=False,junction_step=True,model_floor=None)
    assert np.array_equal(a.visible_floor,b.visible_floor)
