"""Convert sampled particle orientation matrices to continuous native Euler tracks."""

import math

import numpy as np


def euler_track(matrices):
    previous = np.zeros(3)
    output = []
    for r in matrices:
        xy = math.hypot(r[0, 0], r[1, 0])
        pitch = math.degrees(math.atan2(-r[2, 0], xy))
        if xy < 1e-7:
            roll = previous[2]
            yaw = math.degrees(math.atan2(-r[0, 1], r[1, 1])) + math.copysign(1., pitch)*roll
        else:
            yaw = math.degrees(math.atan2(r[1, 0], r[0, 0]))
            roll = math.degrees(math.atan2(r[2, 1], r[2, 2]))
        choices = np.array([[pitch, yaw, roll], [180-pitch, yaw+180, roll+180]])
        choices = previous + (choices-previous+180) % 360 - 180
        previous = choices[np.argmin(np.linalg.norm(choices-previous, axis=1))]
        output.append(previous)
    return np.array(output).T
