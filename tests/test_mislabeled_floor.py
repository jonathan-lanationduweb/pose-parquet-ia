"""Mislabeled Floor Release V1: furniture labels on floor, given back only when the photo agrees."""

import numpy as np

from app.services.mislabeled_floor import release_mislabeled_floor

TABLE, RUG = 15, 28


def _room():
    rng = np.random.default_rng(3)
    img = (np.full((200, 300, 3), [190, 150, 110]) + rng.integers(-4, 5, (200, 300, 3))).astype(np.uint8)
    support = np.zeros((200, 300), bool)
    support[80:, :] = True
    labels = np.full((200, 300), 3, np.int32)
    labels[:80] = 0
    return img, support, labels


def test_floor_called_table_at_the_bottom_is_released():
    img, support, labels = _room()
    labels[150:, 100:200] = TABLE          # same planks, the model says "table"
    visible = support & (labels == 3)
    released, report = release_mislabeled_floor(img, support, visible, labels)
    assert released[180, 150] and report[0]["released"]


def test_real_furniture_rug_and_detached_objects_are_kept():
    img, support, labels = _room()
    labels[150:, 20:90] = TABLE
    img[150:, 20:90] = [70, 50, 40]        # a dark table: colour step with the floor
    labels[150:, 120:190] = RUG            # a rug is never released
    labels[100:130, 220:280] = TABLE       # same colour but not reaching the bottom edge
    visible = support & (labels == 3)
    released, _ = release_mislabeled_floor(img, support, visible, labels)
    assert not released.any()


def test_rug_cut_by_the_bottom_edge_gets_parquet_whole_rug_stays():
    from app.services.mislabeled_floor import release_edge_rug

    _, support, labels = _room()
    labels[192:, 40:160] = RUG              # thin band cut by the frame: a bath mat half outside
    labels[120:185, 180:280] = RUG          # a whole rug, fully in the picture
    labels[120:, 200:260] = RUG             # ... even when it reaches the bottom edge, it is tall
    visible = support & (labels == 3)
    released, report = release_edge_rug(support, visible, labels)
    assert released[195, 100] and not released[150, 230] and not released[199, 230]
    assert sum(r["released"] for r in report) == 1


def test_rug_split_by_a_bed_is_measured_whole():
    from app.services.mislabeled_floor import release_edge_rug

    _, support, labels = _room()
    labels[120:180, 40:260] = RUG           # a large rug ...
    labels[180:184, 40:260] = 7             # ... crossed by the foot of a bed
    labels[184:, 40:260] = RUG              # its lower part is a thin band at the bottom edge
    visible = support & (labels == 3)
    released, _ = release_edge_rug(support, visible, labels)
    assert not released.any()


def test_floor_specks_go_back_to_the_floor_real_objects_stay():
    from app.services.mislabeled_floor import release_floor_specks

    img, support, labels = _room()
    foreground = np.zeros_like(support)
    foreground[150:156, 50:60] = True       # speck the model calls floor, floor colour
    foreground[150:156, 150:160] = True     # same, but a dark object the model calls floor
    img[150:156, 150:160] = [60, 40, 30]
    foreground[120:160, 220:280] = True     # a real object: model says table
    labels[120:160, 220:280] = TABLE
    released, report = release_floor_specks(img, support, foreground, labels)
    assert released[152, 55] and not released[152, 155] and not released[140, 250]
    assert report["specks"] == 2


def test_speck_on_a_rug_edge_follows_its_colour():
    from app.services.mislabeled_floor import release_floor_specks

    img, support, labels = _room()
    labels[100:150, 50:250] = RUG
    img[100:150, 50:250] = [235, 235, 230]           # white rug
    foreground = labels == RUG
    foreground[150:154, 60:80] = True                # floor-coloured speck on its edge
    foreground[150:154, 150:170] = True              # rug-coloured speck (its fabric)
    img[150:154, 150:170] = [232, 232, 228]
    released, _ = release_floor_specks(img, support, foreground, labels)
    assert released[151, 70] and not released[151, 160] and not released[120, 100]


def test_shadowed_floor_under_a_hung_cabinet_is_floor_bright_object_is_not():
    from app.services.mislabeled_floor import release_shadowed_floor

    img, support, labels = _room()
    visible = support.copy()
    visible[120:160, 200:300] = False                 # shadow under a wall-hung vanity
    img[120:160, 200:300] = (img[120:160, 200:300] * 0.3).astype(np.uint8)
    visible[170:190, 20:60] = False                   # a bright object the model calls floor
    img[170:190, 20:60] = [250, 250, 250]
    released, report = release_shadowed_floor(img, support, visible, labels)
    assert released[140, 250] and not released[180, 40]
    assert [r["released"] for r in report].count(True) == 1
