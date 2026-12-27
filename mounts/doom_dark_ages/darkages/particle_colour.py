"""Apply the source particle declaration's RGB and HSV controls to its colour inputs."""

import math

import numpy as np

from mounts.doom_dark_ages.darkages.read.presentation import items


def adjusted(rgba, scale, hue, saturation, value):
    r, g, b = np.asarray(rgba[:3], dtype=np.float32) * scale * np.float32(255)
    high, low = max(r, g, b), min(r, g, b)
    chroma = high - low
    angle = sat = np.float32(0)
    if chroma:
        sat = chroma / high * np.float32(255)
        if r == high:
            angle = (g - b) / chroma
        elif g == high:
            angle = (b - r) / chroma + np.float32(2)
        else:
            angle = (r - g) / chroma + np.float32(4)
        angle *= np.float32(60)
        if angle < 0:
            angle += np.float32(360)
    angle = np.float32(math.fmod(angle + hue, 360))
    high *= value
    chroma = high * (sat * saturation) / np.float32(255)
    low = high - chroma
    sector = angle / np.float32(60)
    if angle <= 60:
        rgb = (high, low + sector * chroma, low)
    elif angle < 120:
        rgb = (low - (sector - 2) * chroma, high, low)
    elif angle < 180:
        rgb = (low, high, low + (sector - 2) * chroma)
    elif angle < 240:
        rgb = (low, low - (sector - 4) * chroma, high)
    elif angle <= 300:
        rgb = (low + (sector - 4) * chroma, low, high)
    else:
        rgb = (high, low, low - (angle - 360) / 60 * chroma)
    return (*np.asarray(rgb, dtype=np.float32) * np.float32(1 / 255), rgba[3])


def rendering_stages(decl):
    source = items(decl.get("stages"))
    ctrl = decl.get("colorAdjustment")
    if not ctrl:
        return source
    scale = np.array([float(ctrl.scalar("rgbScale", k, default="1")) for k in "xyz"], dtype=np.float32)
    hue, saturation, value = (np.float32(ctrl.scalar(name, default=default)) for name, default in
                              (("hueShift", "0"), ("saturationScale", "1"), ("valueScale", "1")))
    if np.all(scale == 1) and hue == 0 and saturation == value == 1:
        return source

    def paint(node, gain):
        rgba = tuple(float(node.scalar(k, default="1")) for k in "rgba")
        for key, component in zip("rgb", adjusted(rgba, scale, hue, saturation, gain)):
            node.set(key, format(component, ".9g"))

    def points(node, gain):
        for point in items(node):
            paint(point.ensure("color"), gain)

    stages = tuple(stage.copy() for stage in source)
    for stage in stages:
        points(stage.find("color", "colorGradient", "gradient", "points"), value)
        for module, gain_name, hdr_name in (("color", "overbright", "overbrightHDR"), ("emissive", "scale", "scaleHDR")):
            channel = stage.get(module)
            if not channel:
                continue
            tint = channel.find("color", "initialColor")
            age = channel.find("color", "colorGradient", "points")
            # Stock omits the colour instruction for a white tint with default gain and no age stops.
            if (items(age) or tint and any(float(tint.scalar(k, default="1")) != 1 for k in "rgba")
                    or float(channel.scalar(gain_name, "baseValue", default="1")) != 1
                    or items(channel.find(gain_name, "modifiers"))
                    or float(channel.scalar(hdr_name, "baseValue", default="0")) > 0
                    or module == "emissive" and items(channel.find(hdr_name, "modifiers"))):
                paint(channel.ensure("color").ensure("initialColor"), value)
                points(age, np.float32(1))
    return stages
