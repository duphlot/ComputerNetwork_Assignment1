from daemon.proxy import resolve_routing_policy

routes = {"app1.local": ("10.0.0.5:9001", "round-robin")}

target = resolve_routing_policy("app1.local", routes)
print("app1.local goes to", target)
if target != ("10.0.0.5", "9001"):
    raise ValueError("wrong backend")

print("unknown host goes to", resolve_routing_policy("abc.local", routes))
