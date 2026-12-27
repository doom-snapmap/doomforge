"""A narrow face cut by near-coincident supporting planes must survive simplification."""

import numpy as np

from mounts.sdk.doom2016.model import dmodel


def test_tiny_corner_keeps_shared_edges_of_convex_fragment():
    # Fourteen distinct positions in a two-layer collision shell. The
    # straight-edge test previously reduced one face to the segment [9, 8].
    points = np.array([
        [-72.1623, -5.0945, -1.8202],
        [-72.1612, -5.0945, -1.817],
        [-66.3679, 11.2983, 0.7964],
        [-60.8868, 0.3303, -35.5899],
        [-60.8846, 0.328, -35.5889],
        [-44.3395, 25.7258, -23.8574],
        [-44.3395, 25.7282, -23.8574],
        [-40.6102, -25.0486, -27.0806],
        [-35.0085, 11.9898, 9.389],
        [-35.0075, 11.9898, 9.3868],
        [-30.6771, -19.6972, -7.0363],
        [-30.6769, -19.6996, -7.031],
        [-26.0017, 15.7357, -36.7088],
        [-25.9985, 15.7357, -36.71],
    ])
    hull, _, report = dmodel.piece_hull(points, scale=50.7768)
    assert report["max_outside"] < 1e-6
    assert min(map(len, hull.polys)) >= 3
    assert len(hull.verts) - len(hull.edges) + len(hull.planes) == 2
