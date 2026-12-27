"""Parametric four-way blank room. The wall return is the R2 industrial profile."""
import numpy as np

from mounts.sdk.core.world import (Frame, Collision, Acoustics, Portal, Model, Anchor, World, Sky, Light,
                                  Probe, Look, Behavior)
from mounts.sdk.core.world_geometry import quad, box_surfaces, traces
from mounts.sdk.doom2016.world.lighting import directions


def _look(key, base, edge):
    v,u = np.mgrid[:256,:256]
    groove = (v<4)|(u<4)
    color = np.where(groove[:,:,None],edge,base)
    normal = np.tile([128,128,255], (256,256,1))
    normal[:,4,0] = normal[4,:,1] = 170
    normal[:,-1,0] = normal[-1,:,1] = 86
    return Look(key,np.dstack((color,np.full_like(u,255))).astype("u1"),normal.astype("u1"),
                np.full((256,256,3),80,"u1"))


def _sky():
    faces = {}
    for name,ray in zip(("px","nx","py","ny","pz","nz"),directions(256),strict=True):
        x,y,z = np.moveaxis(ray,-1,0)
        haze = np.exp(-3*np.abs(z))
        sky = np.array([38,88,164])+haze[:,:,None]*[188,133,66]
        sun = np.exp(180*(.6*x+.8*z-1))
        clouds = np.clip(np.cos(x*25+y*19)*np.sin(y*9+z*16)+.4,0,1)
        rgb = sky+sun[:,:,None]*[1024,890,562]+clouds[:,:,None]*42
        faces[name] = np.clip(np.dstack((rgb,np.full_like(x,255))),0,255).astype("u1")
    return Sky("sky",faces)


def build(package):
    w,d,h = package["size"]
    x,y = w/2,d/2
    bounds = (-x,-y,0,x,y,h)
    walls, doors = [], []
    for axis,r,t in ((0,x,y),(1,y,x)):
        for sign in (-1,1):
            def point(a,b,z):
                return (a*sign,b,z) if axis == 0 else (b,a*sign,z)
            p = point(r,-256,0)+point(r,256,256)
            doors.append(Portal(p, point(1,0,0)))
            for a,b,low in ((-t,-192,0),(192,t,0),(-192,192,256)):
                ends = np.array([point(r-32,a,low),point(r,b,h)])
                walls.extend(box_surfaces("panels",tuple(np.r_[ends.min(0),ends.max(0)])))
    def plane(a,b,c,e,z,mat,normal):
        return quad(mat,[(a,b,z),(c,b,z),(c,e,z),(a,e,z)],(0,0,normal))
    floor = plane(-x,-y,x,y,0,"grid",1)
    walls.append(floor)
    for a,b,c,e in ((-x,-y,x,-384),(-x,384,x,y),(-x,-384,-384,384),(384,-384,x,384)):
        walls.append(plane(a,b,c,e,h,"panels",-1))
    solid = traces(walls)
    walls.append(plane(-384,-384,384,384,h,"sky",-1))
    walls.append(plane(-576,448,-448,576,.25,"jump",1))
    walls.append(plane(120,-40,200,40,.25,"travel",1))
    cx,cy,_ = package["lift"]
    walls.extend(box_surfaces("lift",(cx-156,cy-12,0,cx-132,cy+12,48)))
    light = tuple(Light(f"lamp_{i}",(a,b,h-80),(960,960,h+120),(.88,.94,1.))
                  for i,(a,b) in enumerate(((-576,-576),(-576,576),(576,576),(576,-576),(0,0))))
    lift = tuple(box_surfaces("lift",(-128,-128,-12,128,128,12)))
    start = tuple(package["lift"])
    features = (Behavior("elevator","lift",dict(entity="lift",stops=[start,(*start[:2],start[2]+256)],
                                               duration=2,accel=.25,decel=.25,blocked="stop")),
                Behavior("interactable","call",dict(at=(start[0]-144,start[1],48),reach=96,lift="lift")),
                Behavior("jump_pad","jump",dict(center=(-512,512,16),half_extents=(64,64,32),
                                                target=(0,512,24),flight_time=1.1,cooldown=1.5)))
    return World(Frame(bounds), tuple(walls), Collision(solid,traces([floor]),((-x+32,-y+32,0,x-32,y-32,h-32),)),
                 (_look("grid",(143,152,160),(40,45,50)),_look("panels",(211,216,218),(77,91,100)),
                  _look("lift",(240,150,43),(48,46,40)), _look("jump",(39,197,165),(20,55,53)),
                  _look("travel",(68,116,245),(29,37,63))),tuple(doors),_sky(),
                 Acoustics(environments=(((0,0,80),"sp_foundry_mainroom","int_large"),)),
                 lights=light,probes=(Probe("central",(0,0,250),(x,y,h/2)),),
                 models=(Model("lift",start,lift,traces(lift)),), anchors=(Anchor("entry",(0,0,24)),),
                 behaviors=features)
