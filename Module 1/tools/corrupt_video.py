from pathlib import Path

input_file = Path("data/replay/sample_video1.mp4")
output_file = Path("data/replay/corrupted_fixture.mp4")

data = input_file.read_bytes()

cutoff = int(len(data) * 0.90)

output_file.write_bytes(data[:cutoff])

print("Original size:", len(data), "bytes")
print("Corrupted size:", cutoff, "bytes")
print("Created:", output_file)