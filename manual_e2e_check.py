import protocol
from sensor.node import OurStrategy
from server.server import Server
from tests.test_end_to_end import storm

# Create one sensor and one server
sensor = OurStrategy()
server = Server()

# Generate sensor readings
readings = storm()

for reading in readings:
    sensor.on_reading(reading)

# Prepare frames for a communication opportunity
now = readings[-1].t_s
frames = sensor.plan_contact(500, now)

print("Number of frames:", len(frames))

# Examine the outgoing frame sequence
for frame in frames:
    packet = protocol.decode(frame)
    print(
        "Type:", packet.type.name,
        "Sequence:", packet.seq,
        "Layer:", packet.layer,
        "Size:", len(frame), "bytes"
    )

# Deliver the frames to the server
for frame in frames:
    ack = server.receive(frame, now)
    if ack:
        sensor.on_ack(ack)

print("Server alerts:", server.alerts)
print("Server event points:", server.event_points)
print("Server evidence:", server.evidence)