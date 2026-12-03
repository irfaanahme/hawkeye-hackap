"""Persist local, normalized visual features for tracked-person evidence crops."""
from contextlib import closing
import sqlite3

import cv2
import numpy as np


def build(directory, events, weights, weights_hash):
    from ultralytics import YOLO

    people = [e for e in events if e["event"] in {"entered", "exited", "seen"}]
    model = YOLO(str(weights))
    with closing(sqlite3.connect(directory / "events.sqlite")) as db, db:
        db.execute("CREATE TABLE visual_embeddings (event_id TEXT PRIMARY KEY REFERENCES events(id), "
                   "dimensions INTEGER NOT NULL, vector_f32le BLOB NOT NULL)")
        for i in range(0,len(people),16):
            batch = people[i:i+16]
            images = [cv2.imread(str(directory / "evidence" / (e["id"] + "-crop.jpg"))) for e in batch]
            if any(image is None for image in images):
                raise ValueError("Missing indexed crop while generating visual features.")
            vectors = model.embed(images, imgsz=96, device="cpu", verbose=False)
            for event, tensor in zip(batch, vectors, strict=True):
                vector = tensor.detach().cpu().numpy().astype("<f4").reshape(-1)
                norm = np.linalg.norm(vector)
                if not np.isfinite(norm) or norm == 0:
                    raise ValueError("Invalid visual feature vector.")
                db.execute("INSERT INTO visual_embeddings VALUES(?,?,?)",
                           (event["id"], vector.size, (vector/norm).astype("<f4").tobytes()))
    return {"count":len(people), "model_weights_sha256":weights_hash, "input_pixels":96,
            "representation":"YOLO pooled appearance features, L2 normalized"}
