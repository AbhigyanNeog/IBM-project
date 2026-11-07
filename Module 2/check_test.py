import pathlib

p = pathlib.Path('/app/module1_data/frames/laptop-webcam-01/000001.jpg')
print("Direct path exists:", p.exists(), "is_file:", p.is_file())

frame_ref = "data/frames/laptop-webcam-01/000001.jpg"
source_id = "laptop-webcam-01"
sequence = 1

candidates = [
    pathlib.Path("/app/module1_data") / frame_ref.replace("data/", ""),
    pathlib.Path("/app/data") / frame_ref.replace("data/", ""),
    pathlib.Path("/app/data/frames") / source_id / f"{sequence:06d}.jpg",
    pathlib.Path("/app/module1_data/frames") / source_id / f"{sequence:06d}.jpg",
]

for c in candidates:
    print("Candidate:", c, "->", c.exists())

