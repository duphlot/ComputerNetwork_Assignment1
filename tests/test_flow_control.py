from streaprous_socket.streaprous_flow_control import Window

w = Window(initial_rwnd=1000)
print("rwnd 1000, 300 in flight, can send:", w.allowed(300))
if w.allowed(300) != 700:
    raise ValueError("wrong")

w.on_rwnd(0)
print("rwnd 0, probe at t=0:", w.probe_due(0))
print("probe at t=0.2:", w.probe_due(0.2))
print("probe at t=0.6:", w.probe_due(0.6))
