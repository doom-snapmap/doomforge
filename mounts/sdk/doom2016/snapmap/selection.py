"""SnapMap's explicit renderInfo selection box, anchored at its base."""

MIN_EXTENT = 4.0


def selection_box(lo, hi, min_extent=MIN_EXTENT):
    """Return the size and offset of the native selection box spanning lo..hi."""
    lo, hi = list(lo), list(hi)
    for i in range(3):
        if hi[i] - lo[i] < min_extent:
            mid = (lo[i] + hi[i]) / 2
            lo[i], hi[i] = mid - min_extent / 2, mid + min_extent / 2
    size = tuple(round(hi[i] - lo[i], 2) for i in range(3))
    offset = (round((lo[0] + hi[0]) / 2, 2), round((lo[1] + hi[1]) / 2, 2), round(lo[2], 2))
    return size, offset


def box_extent(size, offset):
    """Return the corners of the editor box for a renderInfo size and offset."""
    lo = (offset[0] - size[0] / 2, offset[1] - size[1] / 2, offset[2])
    hi = (offset[0] + size[0] / 2, offset[1] + size[1] / 2, offset[2] + size[2])
    return lo, hi
