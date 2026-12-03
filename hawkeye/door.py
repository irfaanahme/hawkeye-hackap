"""Detect a closed-to-open transition in a calibrated region of a fixed camera."""
import cv2
import numpy as np


def region(rect, width, height):
    if len(rect) != 4 or not (0 <= rect[0] < rect[2] <= 1 and 0 <= rect[1] < rect[3] <= 1):
        raise ValueError("Use a normalized rectangle with distinct corners.")
    x, y, r, b = [round(v*s) for v, s in zip(rect, (width, height, width, height))]
    if r-x < 3 or b-y < 3:
        raise ValueError("The calibrated region is too small.")
    return x, y, r, b


def signature(frame, rect):
    x, y, r, b = region(rect, frame.shape[1], frame.shape[0])
    gray = cv2.cvtColor(frame[y:b, x:r], cv2.COLOR_BGR2GRAY)
    return cv2.resize(gray, (16, 16), interpolation=cv2.INTER_AREA).astype(np.float32)


class DoorMonitor:
    def __init__(self, spec):
        self.rect = spec["rect"]
        self.zone = spec["zone"]
        self.templates = [np.asarray(spec[k], dtype=np.float32).reshape(16, 16) for k in ("closed", "open")]
        self.distance = self.error(*self.templates)
        if not np.isfinite(self.distance) or self.distance < 12:
            raise ValueError("Use visually distinct open and closed door references.")
        self.stable = self.candidate = None
        self.since = self.last_known = None

    @staticmethod
    def error(a, b):
        # Subtract a global brightness change; retain the spatial leaf pattern.
        delta = a-b
        return float(np.sqrt(np.mean((delta-np.median(delta))**2)))

    def observe(self, frame, t, boxes):
        x, y, r, b = region(self.rect, frame.shape[1], frame.shape[0])
        blocked = any(max(0, min(r,x2)-max(x,x1))*max(0,min(b,y2)-max(y,y1)) > (r-x)*(b-y)*.15
                      for x1,y1,x2,y2 in boxes)
        state = None
        if not blocked:
            sample = signature(frame, self.rect)
            scores = [self.error(sample, template) for template in self.templates]
            nearest = int(np.argmin(scores))
            if scores[nearest] < self.distance*.38 and abs(scores[0]-scores[1]) > self.distance*.35:
                state = nearest
        if self.last_known is not None and t - self.last_known > 1.2:
            self.stable = self.candidate = None
        if state is None:
            self.candidate = None
            return None
        self.last_known = t
        if self.candidate != state:
            self.candidate, self.since = state, t
            return None
        if t-self.since < .3 or state == self.stable:
            return None
        previous, self.stable = self.stable, state
        return (self.since, (x,y,r,b)) if previous == 0 and state == 1 else None


def calibrate_from_clip(source, rect, closed_seconds, open_seconds, zone):
    """Build appearance references from two operator-reviewed frames of a fixed door."""
    reader = cv2.VideoCapture(str(source))
    try:
        if not reader.isOpened():
            raise ValueError("Cannot open the door calibration clip.")
        spec = {"zone":zone,"rect":list(rect)}
        for label,t in (("closed",closed_seconds),("open",open_seconds)):
            if not np.isfinite(t) or t<0:
                raise ValueError("Use clip-relative seconds for calibration.")
            reader.set(cv2.CAP_PROP_POS_MSEC,t*1000)
            ok, frame = reader.read()
            if not ok:
                raise ValueError(f"Cannot read the {label} reference frame.")
            spec[label] = signature(frame,rect).astype(int).tolist()
        DoorMonitor(spec)
        return spec
    finally:
        reader.release()
