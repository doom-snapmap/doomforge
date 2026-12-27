"""Shadowless camera-side point lights for Dark Ages prop photography."""
import math

from src._palette_refs_corpus import CORPUS_PALETTE_REFS
from mounts.sdk.doom2016.rawmap.values import Mat2D
from tools.mods.campaign_tile_icons import camera_axes
from tools.mods.studio_geometry import DEFAULT_REAIM_YAW_DEG, DEFAULT_REAIM_PITCH_DEG

INHERIT = "snapmaps/light/user_dynamic_point"
LIGHT_CLASS = "idSnapMapGameEntity_Light"
GIZMO_RADIUS = math.sqrt(3)*80  # 160 x 160 x 160 in snapeditorentitydef/light/user_point.


def outside_crops(point, stations, camera):
    """Require the stock 160-unit light gizmo to clear every reachable station crop."""
    tx,ty=camera.crop_tan()
    tx=math.tan(math.atan(tx)+math.radians(DEFAULT_REAIM_YAW_DEG+2))
    ty=math.tan(math.atan(ty)+math.radians(DEFAULT_REAIM_PITCH_DEG+2))
    for station in stations:
        pose=station["pose"]
        # A station's opaque back wall covers the entire camera envelope. Ignore objects
        # whose full editor icon is behind that wall for forward-looking (+Y) stations.
        if point[1]-GIZMO_RADIUS > station["wall"]["position"][1]+station["wall"]["size"][1]/2:
            continue
        f,r,u=camera_axes(*pose["angles"][:2])
        offset=[x-y for x,y in zip(point,pose["target"])]
        depth=sum(x*y for x,y in zip(offset,f))+pose["max_distance"]
        side=sum(x*y for x,y in zip(offset,r))
        height=sum(x*y for x,y in zip(offset,u))
        if (depth+GIZMO_RADIUS>=0
            and abs(side)<=tx*depth+GIZMO_RADIUS*math.hypot(1,tx)
            and abs(height)<=ty*depth+GIZMO_RADIUS*math.hypot(1,ty)):
            return False
    return True


def key_light(station, grid, intensity, stations, camera):
    """Move the point diagonally in front of the subject, outside the entire re-aim crop."""
    pose = station["pose"]
    forward, right, up = camera_axes(*pose["angles"][:2])
    distance, radius = pose["distance"], pose["radius"]
    target = pose["target"]
    # The closest edge of the light icon must clear the farthest camera's crop.
    nearest = .63*distance
    far_depth = pose.get("max_distance", 1.3*distance)-nearest
    side = max(.7*distance, .8*far_depth+1.5*GIZMO_RADIUS)
    high = .19*distance
    # Aim across the subject from the roomier side.
    sides = (1,-1) if target[0]<0 else (-1,1)
    room = ((-grid[0]/2,grid[0]/2),(1280-grid[1]/2,1280+grid[1]/2),(0,grid[2]))
    # Tightly packed small props need additional height to keep the 160-unit editor icon
    # out of adjacent camera crops. The first candidate is the measured pilot pose.
    point=None
    for rise in (0., 2*GIZMO_RADIUS, 4*GIZMO_RADIUS, 8*GIZMO_RADIUS, 16*GIZMO_RADIUS):
        for sign in sides:
            candidate=[target[i]-nearest*forward[i]+sign*side*right[i]+high*up[i] for i in range(3)]
            candidate[2]+=rise
            if (all(lo+8 < x < hi-8 for x,(lo,hi) in zip(candidate,room))
                and outside_crops(candidate,stations,camera)):
                point=candidate
                break
        if point is not None:
            break
    if point is None:
        raise ValueError(f"No in-room key light outside all camera crops for {station['slug']}")
    reach = 1.7*(math.dist(point,target)+radius)
    return {"spawnPosition":dict(zip("xyz",point)), "spawnOrientation":Mat2D(),
            "lightColorParam":{"constantValue":{"r":1.0,"g":1.0,"b":1.0,"a":1.0}},
            "startOn":True, "lightIntensity":intensity,
            "lightRadius":dict.fromkeys("xyz",reach), "lightMaterial":"lights/square_fill_soft",
            "castShadows":False, "staticLight":False, "dynamicLightSpecularScale":.5,
            "maxVisibleRange":max(10000.,2*reach)}


def add_keys(doc, batch, intensities, grid, camera):
    """Append after authored stations to keep every pre-existing tile and backdrop UID."""
    edits = {}
    for station in batch:
        slug = station["slug"]
        intensity = float(intensities.get(slug, 0))
        if not math.isfinite(intensity) or intensity < 0:
            raise ValueError(f"Expected non-negative finite studio key intensity for {slug}")
        if intensity:
            edits[slug] = key_light(station, grid, intensity, batch, camera)

    # Share the available fill where neighbouring keys cover the same subject with the
    # inner half of their radii. Isolated subjects receive the measured full setting.
    shares = dict.fromkeys(edits, 1)
    for station in batch:
        target = station["pose"]["target"]
        covering = [slug for slug, edit in edits.items()
                    if math.dist([edit["spawnPosition"][k] for k in "xyz"],target)
                       < .5*edit["lightRadius"]["x"]]
        for slug in covering:
            shares[slug] = max(shares[slug],len(covering))
    owners = {}
    for slug,edit in edits.items():
        edit["lightIntensity"] /= shares[slug]
        uid = doc.next_safe_uid()
        entity = doc.build_simple_entity(LIGHT_CLASS, uid, INHERIT, edit)
        doc.data["entities"].append(entity)
        doc.extend_instance_entities(uid,0)
        doc.add_entity_refs(uid,INHERIT,CORPUS_PALETTE_REFS)
        owners[slug] = uid
    return owners
