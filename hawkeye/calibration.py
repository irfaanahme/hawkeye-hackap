"""Place corresponding virtual lines on one flat, four-corner ground patch."""
import cv2
import numpy as np


def floor_grid(corners):
    points = np.asarray(corners, dtype=np.float32)
    if points.shape != (4, 2) or not np.isfinite(points).all() or np.any((points < 0) | (points > 1)):
        raise ValueError("Select four ground corners inside the frame.")
    if not cv2.isContourConvex(points) or cv2.contourArea(points) < .002:
        raise ValueError("Walk around the outline in order and choose a larger ground patch.")
    unit = np.float32([[0, 0], [1, 0], [1, 1], [0, 1]])
    transform = cv2.getPerspectiveTransform(unit, points)
    gates = []
    for axis in (0, 1):
        for number, level in enumerate((.2, .4, .6, .8), 1):
            def project(along, across):
                x, y = (across, along) if axis == 0 else (along, across)
                u, v, w = transform @ (x, y, 1.)
                return [float(u / w), float(v / w)], float(w)

            a, wa = project(0, level)
            b, wb = project(1, level)
            positive, _ = project(.5, level + .1)
            gates.append({"zone": f"Floor {'XY'[axis]}{number}", "shared": True,
                          "line": [a, b], "positive": positive, "ordered_endpoints": True,
                          "end_weight_ratio": wb / wa})
    return gates
